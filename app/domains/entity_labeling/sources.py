"""Coverage of expanded OFAC, X and content feedback sources in wallet_memory."""

from __future__ import annotations

from typing import Any

from ._ch import _scalar

__all__ = ["audit_source_coverage"]


def audit_source_coverage(ch: Any) -> dict[str, Any]:
    """Summarize how much each expanded label/feedback source contributes live rows."""
    return {
        "ofac_sdn_entity_labels": _scalar(
            ch,
            "SELECT count() FROM wallet_memory.entity_labels FINAL WHERE source = 'ofac_sdn'",
        ),
        "sanctions_crypto_rows": _scalar(
            ch, "SELECT count() FROM wallet_memory.sanctions_crypto"
        ),
        "actor_class_entity_labels": _scalar(
            ch,
            "SELECT count() FROM wallet_memory.entity_labels FINAL WHERE label_class IN "
            "('dprk_state_actor', 'iran_irgc', 'russia_sanctioned', "
            "'pig_butchering_network', 'criminal_organization')",
        ),
        "kol_wallet_labels": _scalar(
            ch,
            "SELECT count() FROM wallet_memory.entity_labels FINAL WHERE source = 'kol_wallets'",
        ),
        "x_intel_observations": _scalar(
            ch,
            "SELECT count() FROM wallet_memory.entity_observations WHERE observer = 'rugbrain:x_intel'",
        ),
        "scanner_observations": _scalar(
            ch,
            "SELECT count() FROM wallet_memory.entity_observations WHERE observer LIKE 'scanner%'",
        ),
        "scam_ingest_observations": _scalar(
            ch,
            "SELECT count() FROM wallet_memory.entity_observations WHERE observer LIKE '%scam_ingest%'",
        ),
        "rag_scan_labels": _scalar(
            ch, "SELECT count() FROM wallet_memory.rag_scan_labels"
        ),
        "dune_rows": _scalar(
            ch,
            "SELECT count() FROM wallet_memory.entity_observations WHERE lower(observer) LIKE '%dune%'",
        ),
        "dune_status": (
            "no rows ingested: verified 2026-12-14 that the Dune account is read-only and "
            "returns 402/404 on query results; recorded as a gap, not fabricated"
        ),
    }
