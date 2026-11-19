"""Langfuse LLM observability — v4 API, opt-in, and honest when it is off.

WHY THIS FILE WAS REWRITTEN (2026-11-19)
    It called ``lf.trace(...)``. Langfuse **v4 removed ``.trace()``** — measured on
    the installed 4.14.1, ``hasattr(Langfuse, "trace") is False``. The call sat
    inside a bare ``except Exception`` that logged a warning, so every "traced"
    agent call returned ``None`` and produced nothing. The code read as
    instrumented and was not.

    It was also **never called**: ``trace_agent_call`` had zero call sites outside
    this module's own re-export, and Langfuse was not deployed (nothing listening on
    ``:3004``, no container). So the fleet had a tracer that could not trace, aimed
    at a service that was not running, called by nobody.

    Decision (see ``standards/docs/LLM-OBSERVABILITY.md``): keep Langfuse as the
    LLM-observability lane, implement the **v4** API correctly, and make "off" an
    explicit, visible state rather than a silent one.

CONTRACT
    * ``LANGFUSE_ENABLED=false`` (the default) — every entry point is a cheap no-op
      that logs once. No client is constructed, no network call, no exception.
    * ``LANGFUSE_ENABLED=true`` — a real v4 client. If it cannot reach the host the
      first call raises ``LangfuseUnavailable`` rather than pretending to succeed.
      A tracer that silently does nothing is the defect this file exists to remove.
"""

from __future__ import annotations

import os
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)

_langfuse_client: Any | None = None
_warned_disabled = False


class LangfuseUnavailable(RuntimeError):
    """Tracing was enabled but Langfuse could not be reached.

    Raised instead of returning ``None`` so a caller cannot mistake "no trace" for
    "trace recorded". The previous implementation swallowed exactly this.
    """


def _enabled() -> bool:
    """Whether LLM tracing is switched on. Default OFF — opt in explicitly."""
    return os.getenv("LANGFUSE_ENABLED", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _probe_host(host: str) -> None:
    """Fail synchronously when *host* is unreachable.

    The v4 client's exporter runs on a background thread and reports connection
    failures there, where no caller can catch them. One short TCP connect tells us
    the same thing while we still have a stack to raise from.

    Deliberately cheap and bounded: a 2 s connect timeout, no HTTP request, no
    retry. The question is only "is something listening", not "is it healthy" —
    health is the deployment's job, and a slow probe would make tracing opt-in
    cost a startup delay.
    """
    import socket
    from urllib.parse import urlparse

    parsed = urlparse(host)
    hostname = parsed.hostname or "localhost"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((hostname, port), timeout=2.0):
            return
    except OSError as exc:
        raise LangfuseUnavailable(
            f"LANGFUSE_ENABLED=true but {host} is not reachable ({exc}). "
            "Either start Langfuse (fleet-infra/rmi-infra/langfuse-compose.yml) or "
            "set LANGFUSE_ENABLED=false. Tracing will not silently no-op."
        ) from exc


def get_langfuse() -> Any | None:
    """The Langfuse v4 client, or ``None`` when tracing is disabled.

    Returns ``None`` rather than raising when disabled: callers should not need a
    try/except to run with tracing off. When *enabled*, a construction failure is a
    real error and propagates.
    """
    global _langfuse_client, _warned_disabled

    if not _enabled():
        if not _warned_disabled:
            logger.info(
                "langfuse_disabled — set LANGFUSE_ENABLED=true with LANGFUSE_HOST to record LLM traces"
            )
            _warned_disabled = True
        return None

    if _langfuse_client is None:
        # Imported lazily so a deployment that never enables tracing does not pay
        # the import cost on every start.
        from langfuse import Langfuse

        public_key = os.getenv("LANGFUSE_PUBLIC_KEY", "")
        secret_key = os.getenv("LANGFUSE_SECRET_KEY", "")
        host = os.getenv("LANGFUSE_HOST", "http://localhost:3004")
        if not public_key or not secret_key:
            raise LangfuseUnavailable(
                "LANGFUSE_ENABLED=true but LANGFUSE_PUBLIC_KEY/LANGFUSE_SECRET_KEY are unset "
                "— refusing to construct a client that cannot authenticate"
            )

        # REACHABILITY IS CHECKED HERE, NOT LEFT TO THE SDK.
        # The v4 client starts a background OTLP exporter thread. When LANGFUSE_HOST
        # is unreachable that thread raises requests.ConnectionError *asynchronously*,
        # from a thread the caller never sees — measured 2026-11-19. A traceback is
        # printed and nothing can catch it, so "tracing enabled but Langfuse is down"
        # would appear as a random background crash rather than a startup error.
        # A synchronous probe turns it into a typed, catchable failure at the point
        # of use — which is the whole reason this module exists.
        _probe_host(host)

        _langfuse_client = Langfuse(
            public_key=public_key, secret_key=secret_key, host=host
        )
    return _langfuse_client


def trace_agent_call(
    agent_name: str,
    input_data: dict[str, Any],
    output_data: dict[str, Any],
    **kwargs: Any,
) -> str | None:
    """Record one agent call as a Langfuse event. Returns the trace id, or ``None``.

    Uses the **v4** surface: ``create_event`` writes a discrete observation with
    input/output. (v3's ``.trace()`` no longer exists; ``start_as_current_observation``
    is the right call for a *span around work in progress*, which is not what this
    function receives — it is handed a completed call.)

    ``None`` means tracing is disabled. It never means "tried and failed" — that
    raises ``LangfuseUnavailable``.
    """
    client = get_langfuse()
    if client is None:
        return None

    try:
        event = client.create_event(
            name=f"agent:{agent_name}",
            input=input_data,
            output=output_data,
            metadata=kwargs or None,
        )
    except Exception as exc:  # noqa: BLE001 — surface as a typed failure, never swallow
        raise LangfuseUnavailable(
            f"create_event failed for agent={agent_name}: {exc}"
        ) from exc

    # v4 returns an event object; the id lives on `.id` or is derivable from the
    # trace. Report what we actually have rather than inventing a value.
    trace_id = getattr(event, "trace_id", None) or getattr(event, "id", None)
    return str(trace_id) if trace_id is not None else None


def flush() -> None:
    """Flush buffered events. No-op when tracing is disabled."""
    client = _langfuse_client
    if client is None:
        return
    flush_fn = getattr(client, "flush", None)
    if callable(flush_fn):
        flush_fn()


__all__ = ["LangfuseUnavailable", "flush", "get_langfuse", "trace_agent_call"]
