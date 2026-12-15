"""Audit CEX/DEX (infrastructure) exclusion integrity against risk and sanctions."""

from __future__ import annotations

from typing import Any

from ._ch import _infra_sql, _risk_sql, _rows, _scalar

__all__ = ["audit_exclusion_integrity"]


def _resolution(entity_types: list[str], label_classes: list[str]) -> str:
    flags = {str(v) for v in entity_types + label_classes}
    if {
        "sanctioned",
        "dprk_state_actor",
        "iran_irgc",
        "russia_sanctioned",
        "pig_butchering_network",
        "criminal_organization",
    } & flags:
        return "sanctioned_infra_review: keep sanction label, verify infra exclusion separately"
    if {"malicious", "scam", "phishing", "exploiter"} & flags:
        return "risk_precedence: do not silently exclude as CEX/DEX"
    return "classify"


def audit_exclusion_integrity(ch: Any, limit: int = 10) -> dict[str, Any]:
    """Report addresses where infrastructure labels collide with risk/sanction labels."""
    same_row_conflicts = _scalar(
        ch,
        f"SELECT count() FROM wallet_memory.entity_labels FINAL WHERE {_infra_sql()} AND {_risk_sql()}",
    )
    cross_class_groups = _scalar(
        ch,
        "SELECT count() FROM (SELECT address, chain_id FROM wallet_memory.entity_labels "
        f"GROUP BY address, chain_id HAVING countIf({_infra_sql()}) > 0 AND countIf({_risk_sql()}) > 0)",
    )
    cex_dex_risk_groups = _scalar(
        ch,
        "SELECT count() FROM (SELECT address, chain_id FROM wallet_memory.entity_labels "
        "GROUP BY address, chain_id "
        f"HAVING hasAny(groupUniqArray(entity_type), ['exchange', 'dex']) AND countIf({_risk_sql()}) > 0)",
    )
    sanctioned_infra_wallet_rows = _scalar(
        ch,
        "SELECT count() FROM ("
        "SELECT address, chain_id FROM wallet_memory.wallet_labels WHERE is_sanctioned = 1 "
        "GROUP BY address, chain_id) s INNER JOIN ("
        "SELECT DISTINCT address, chain_id FROM wallet_memory.entity_labels "
        f"WHERE {_infra_sql()}) e "
        "ON lowerUTF8(s.address) = lowerUTF8(e.address) AND s.chain_id = e.chain_id",
    )
    sample_rows = _rows(
        ch,
        "SELECT address, chain_id, groupUniqArray(entity_type) AS ets, "
        "groupUniqArray(label_class) AS lcs, groupArray(name) AS names, "
        "groupArray(source) AS sources FROM wallet_memory.entity_labels "
        "GROUP BY address, chain_id "
        f"HAVING countIf({_infra_sql()}) > 0 AND countIf({_risk_sql()}) > 0 "
        f"ORDER BY chain_id, address LIMIT {int(limit)}",
    )
    samples = [
        {
            "address": row[0],
            "chain_id": row[1],
            "entity_types": sorted(str(v) for v in row[2]),
            "label_classes": sorted(str(v) for v in row[3]),
            "names": [str(v) for v in row[4]][:5],
            "sources": sorted({str(v) for v in row[5]}),
            "resolution": _resolution(
                sorted(str(v) for v in row[2]), sorted(str(v) for v in row[3])
            ),
        }
        for row in sample_rows
    ]
    return {
        "same_row_infra_risk_conflicts": same_row_conflicts,
        "cross_class_infra_risk_groups": cross_class_groups,
        "cex_dex_risk_groups": cex_dex_risk_groups,
        "wallet_labels_sanctioned_infra_join": sanctioned_infra_wallet_rows,
        "samples": samples,
        "policy": (
            "Infrastructure exclusion must be class-field or brand-name evidence; a risk or "
            "sanction label takes precedence over CEX/DEX exclusion, except sanctioned exchange "
            "deposits which require explicit review and must never lose their sanction label."
        ),
    }
