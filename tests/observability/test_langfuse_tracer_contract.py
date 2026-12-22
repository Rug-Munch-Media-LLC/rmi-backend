"""The Langfuse tracer must never lie about whether it recorded a trace.

WHY THIS FILE EXISTS
    ``app/observability/langfuse_tracer.py`` called ``lf.trace(...)``. Langfuse
    **v4 removed that method** (measured on 4.14.1: ``hasattr(Langfuse, "trace")``
    is ``False``). The call sat inside a bare ``except Exception`` that logged a
    warning, so every traced agent call returned ``None`` and recorded nothing —
    while the module read as instrumentation.

    Below it, two more layers of the same defect: Langfuse was not deployed, and
    when it was, ingestion "succeeded" (HTTP 200, job queued) but no worker
    consumed the queue, so ClickHouse stayed empty and ``/api/public/traces``
    returned 0.

    The invariant these tests pin: **every state is distinguishable**.
    Disabled is ``None``. Enabled-but-broken RAISES. Only "recorded" returns an id.
    A tracer that cannot tell those apart is the bug.
"""

from __future__ import annotations

import pytest

from app.observability import langfuse_tracer


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    """Each test starts with no cached client and no ambient config."""
    monkeypatch.setattr(langfuse_tracer, "_langfuse_client", None, raising=False)
    monkeypatch.setattr(langfuse_tracer, "_warned_disabled", False, raising=False)
    for var in (
        "LANGFUSE_ENABLED",
        "LANGFUSE_PUBLIC_KEY",
        "LANGFUSE_SECRET_KEY",
        "LANGFUSE_HOST",
    ):
        monkeypatch.delenv(var, raising=False)


class TestDisabledIsExplicit:
    def test_default_is_off(self):
        """No LANGFUSE_ENABLED means tracing is off, not 'on and failing'."""
        assert langfuse_tracer.get_langfuse() is None

    def test_disabled_returns_none_not_an_id(self):
        assert langfuse_tracer.trace_agent_call("any", {"a": 1}, {"b": 2}) is None

    def test_disabled_never_raises(self):
        """Off must be cheap and safe — callers should not need a try/except."""
        assert langfuse_tracer.trace_agent_call("any", {}, {}) is None
        assert langfuse_tracer.flush() is None

    @pytest.mark.parametrize("value", ["false", "0", "no", "off", ""])
    def test_falsey_values_are_off(self, monkeypatch, value):
        monkeypatch.setenv("LANGFUSE_ENABLED", value)
        assert langfuse_tracer.get_langfuse() is None

    @pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on"])
    def test_truthy_values_enable(self, monkeypatch, value):
        monkeypatch.setenv("LANGFUSE_ENABLED", value)
        monkeypatch.setenv("LANGFUSE_HOST", "http://127.0.0.1:9")  # closed port
        monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
        monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-test")
        with pytest.raises(langfuse_tracer.LangfuseUnavailable):
            langfuse_tracer.get_langfuse()


class TestEnabledButBrokenRaises:
    def test_missing_credentials_raises(self, monkeypatch):
        """Enabled with no keys is a configuration error, not a silent no-op."""
        monkeypatch.setenv("LANGFUSE_ENABLED", "true")
        with pytest.raises(
            langfuse_tracer.LangfuseUnavailable, match="PUBLIC_KEY|SECRET_KEY"
        ):
            langfuse_tracer.get_langfuse()

    def test_unreachable_host_raises_at_call_time(self, monkeypatch):
        """A dead host must surface synchronously, not from a background thread.

        The v4 client starts an OTLP exporter on its own thread; when the host is
        unreachable that thread raises where no caller can catch it. ``_probe_host``
        turns it into a typed failure at the point of use instead.
        """
        monkeypatch.setenv("LANGFUSE_ENABLED", "true")
        monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
        monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-test")
        monkeypatch.setenv(
            "LANGFUSE_HOST", "http://127.0.0.1:9"
        )  # discard port, closed
        with pytest.raises(langfuse_tracer.LangfuseUnavailable, match="not reachable"):
            langfuse_tracer.trace_agent_call("agent", {}, {})

    def test_never_returns_none_when_enabled(self, monkeypatch):
        """THE regression: enabled must return an id or raise — never quietly None.

        The old implementation returned ``None`` from a bare except, which is how a
        dead tracer looked healthy for as long as it did.
        """
        monkeypatch.setenv("LANGFUSE_ENABLED", "true")
        monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
        monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-test")
        monkeypatch.setenv("LANGFUSE_HOST", "http://127.0.0.1:9")
        try:
            result = langfuse_tracer.trace_agent_call("agent", {}, {})
        except langfuse_tracer.LangfuseUnavailable:
            return  # correct
        pytest.fail(f"enabled tracer returned {result!r} instead of raising")


class TestNoRemovedApiIsCalled:
    def test_module_does_not_call_removed_trace_method(self):
        """Guard the exact defect: ``Langfuse.trace()`` does not exist in v4.

        Parsed from the AST rather than grepped, so this module's own docstring
        (which names the removed method to explain why it is gone) does not count
        as a call site. A grep would force the explanation out of the file.
        """
        import ast
        import inspect

        tree = ast.parse(inspect.getsource(langfuse_tracer))
        called = {
            node.func.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        }
        assert "trace" not in called, (
            "langfuse_tracer calls .trace(), removed in Langfuse v4 — use create_event "
            "or start_as_current_observation"
        )

    def test_v4_method_used_is_real(self):
        """The method this module calls must exist on the installed client."""
        from langfuse import Langfuse

        for method in ("create_event", "flush"):
            assert hasattr(Langfuse, method), f"Langfuse v4 has no {method}()"
