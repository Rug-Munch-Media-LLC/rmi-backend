"""Label quality metrics computed from live ClickHouse wallet_memory tables."""

from __future__ import annotations

from typing import Any

from ._ch import _infra_sql, _risk_sql, _rows, _scalar

__all__ = ["label_quality_metrics"]


def label_quality_metrics(ch: Any) -> dict[str, Any]:
    """Return a compact quality scorecard for entity_labels and its feedback stores."""
    raw_rows = _scalar(ch, "SELECT count() FROM wallet_memory.entity_labels")
    final_rows = _scalar(ch, "SELECT count() FROM wallet_memory.entity_labels FINAL")
    distinct_addresses = _scalar(
        ch, "SELECT uniqExact(address) FROM wallet_memory.entity_labels FINAL"
    )
    avg_confidence = _rows(
        ch, "SELECT round(avg(confidence), 3) FROM wallet_memory.entity_labels FINAL"
    )
    by_entity_type = [
        {"entity_type": row[0], "rows": int(row[1])}
        for row in _rows(
            ch,
            "SELECT entity_type, count() AS c FROM wallet_memory.entity_labels FINAL "
            "GROUP BY entity_type ORDER BY c DESC LIMIT 12",
        )
    ]
    by_evidence_tier = [
        {"evidence_tier": row[0] or "", "rows": int(row[1])}
        for row in _rows(
            ch,
            "SELECT evidence_tier, count() AS c FROM wallet_memory.entity_labels FINAL "
            "GROUP BY evidence_tier ORDER BY c DESC",
        )
    ]
    by_chain = [
        {"chain_id": row[0], "rows": int(row[1])}
        for row in _rows(
            ch,
            "SELECT chain_id, count() AS c FROM wallet_memory.entity_labels FINAL "
            "GROUP BY chain_id ORDER BY c DESC LIMIT 12",
        )
    ]
    duplicate_groups = _scalar(
        ch,
        "SELECT count() FROM (SELECT address, chain_id, count() AS c FROM wallet_memory.entity_labels "
        "GROUP BY address, chain_id HAVING c > 1)",
    )
    conflicting_groups = _scalar(
        ch,
        "SELECT count() FROM (SELECT address, chain_id FROM wallet_memory.entity_labels "
        f"GROUP BY address, chain_id HAVING countIf({_infra_sql()}) > 0 AND countIf({_risk_sql()}) > 0)",
    )
    zero_coverage_classes = [
        row[0]
        for row in _rows(
            ch,
            "SELECT label_class FROM wallet_memory.v_entity_label_coverage "
            "WHERE addresses = 0 ORDER BY label_class",
        )
    ]
    pending_observations = _scalar(
        ch,
        "SELECT uniqExact(address) FROM wallet_memory.entity_observations "
        "WHERE observer NOT IN ('probe', 'growth:pm_recurrence')",
    )
    high_risk_scan_addresses = _scalar(
        ch,
        "SELECT uniqExact(address) FROM wallet_memory.rag_scan_labels "
        "WHERE risk_level = 'high' AND source NOT LIKE 'sample:%'",
    )
    sanctioned_rows = _scalar(
        ch,
        "SELECT count() FROM wallet_memory.entity_labels FINAL "
        "WHERE entity_type = 'sanctioned' OR label_type IN ('sanctioned', 'state_actor', 'sanctions')",
    )
    return {
        "raw_rows": raw_rows,
        "final_rows": final_rows,
        "duplicate_rows_after_final": max(raw_rows - final_rows, 0),
        "distinct_addresses": distinct_addresses,
        "avg_confidence": float(avg_confidence[0][0] or 0) if avg_confidence else 0.0,
        "sanctioned_rows": sanctioned_rows,
        "duplicate_address_chain_groups": duplicate_groups,
        "infra_risk_conflict_groups": conflicting_groups,
        "pending_observation_addresses": pending_observations,
        "high_risk_scan_addresses": high_risk_scan_addresses,
        "zero_coverage_classes": zero_coverage_classes,
        "by_entity_type": by_entity_type,
        "by_evidence_tier": by_evidence_tier,
        "by_chain": by_chain,
    }
