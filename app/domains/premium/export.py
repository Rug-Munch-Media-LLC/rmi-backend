"""Export schema — one payload for ``GET /scan/{token}.json`` and webhooks.

The file download and the webhook body are the *same object*. That is the
contract, not a convenience: an integrator who tests against the download has
already tested the webhook, and there is only one schema to version.

``schema_version`` is part of the payload and part of the signature base
string, so a consumer can reject an unknown shape instead of mis-parsing it.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime
from typing import Any

from app.domains.referral.links import affiliate_links

SCHEMA_VERSION = "premium.scan.v1"
SIGNATURE_HEADER = "X-RMI-Signature"

#: Fields every export/webhook consumer may rely on.
REQUIRED_KEYS = (
    "schema_version",
    "generated_at",
    "token",
    "chain",
    "risk",
    "bundle_graph",
    "cohorts",
)


def _first(scan: dict[str, Any], snapshot: dict[str, Any], key: str) -> Any:
    return scan.get(key) or snapshot.get(key) or ""


def _risk(scan: dict[str, Any]) -> dict[str, Any]:
    return {
        "safety_score": scan.get("safety_score"),
        "confidence": scan.get("confidence"),
        "risk_level": scan.get("risk_level"),
        "risk_flags": scan.get("risk_flags") or [],
        "green_flags": scan.get("green_flags") or [],
    }


def _market(scan: dict[str, Any]) -> dict[str, Any]:
    fields = (
        "price_usd",
        "market_cap_usd",
        "liquidity_usd",
        "volume_24h_usd",
        "holder_count",
        "dev_holdings_pct",
    )
    return {name: scan.get(name) for name in fields}


def _scanner(scan: dict[str, Any]) -> dict[str, Any]:
    return {
        "deployer_address": scan.get("deployer_address"),
        "scanned_at": scan.get("scanned_at"),
        "modules_run": scan.get("modules_run") or [],
        "modules_skipped": scan.get("modules_skipped") or [],
        "data_sources": scan.get("data_sources") or [],
    }


def _links(scan: dict[str, Any], snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    token = str(_first(scan, snapshot, "token"))
    chain = str(_first(scan, snapshot, "chain"))
    return affiliate_links(token, chain)


def export_payload(
    scan: dict[str, Any],
    *,
    bundle_graph: dict[str, Any],
    rollup: dict[str, Any],
    snapshot: dict[str, Any],
    watchers_n: int = 0,
) -> dict[str, Any]:
    """Build the canonical export/webhook payload.

    Args:
        scan: unified scanner response (already formatted to dict).
        bundle_graph: output of :func:`app.domains.premium.bundle_graph.build_bundle_graph`.
        rollup: output of :func:`app.domains.premium.cohorts.cohort_rollup`.
        snapshot: output of :func:`app.domains.premium.snapshot.snapshot_from_scan`.
        watchers_n: chats watching this token, as of this export.

    Returns:
        JSON-ready payload with ``schema_version`` first so a reader sees the
        contract before the data.
    """
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        "token": str(_first(scan, snapshot, "token")),
        "chain": str(_first(scan, snapshot, "chain")),
        "risk": _risk(scan),
        "market": _market(scan),
        "bundle_graph": bundle_graph,
        "cohorts": rollup.get("cohorts") or {},
        "kol": rollup.get("kol") or [],
        "watch": {"watchers_n": watchers_n},
        "affiliate_links": _links(scan, snapshot),
        "snapshot": snapshot,
        "scanner": _scanner(scan),
    }


def webhook_contract() -> dict[str, Any]:
    """The webhook half of the contract: transport, auth, delivery, schema."""
    return {
        "schema_version": SCHEMA_VERSION,
        "method": "POST",
        "content_type": "application/json",
        "body": "identical to GET /api/v1/scan/{token}.json (see REQUIRED_KEYS)",
        "required_keys": list(REQUIRED_KEYS),
        "headers": {
            SIGNATURE_HEADER: "sha256=<hex hmac of the raw body, key = the subscriber's secret>",
            "X-RMI-Event": "scan.export",
            "X-RMI-Delivery": "deterministic id (token + generated_at), for idempotent retries",
        },
        "retries": "5 attempts, exponential backoff; dedupe on X-RMI-Delivery",
        "rate_limit": "per-IP token bucket; 429 with Retry-After once exhausted",
    }


def sign_body(secret: str, body: bytes) -> str:
    """``sha256=<hex>`` signature for the raw webhook body."""
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def encode(payload: dict[str, Any]) -> bytes:
    """Canonical bytes to sign — must be the bytes that are sent."""
    return json.dumps(payload, separators=(",", ":"), default=str).encode()
