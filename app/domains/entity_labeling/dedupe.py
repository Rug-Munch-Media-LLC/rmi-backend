"""Dedupe audit for entity_labels: duplicate keys, case splits and chain aliases."""

from __future__ import annotations

from typing import Any

from ._ch import _rows, _scalar

__all__ = ["audit_dedupe"]


def audit_dedupe(ch: Any, limit: int = 10) -> dict[str, Any]:
    """Report duplicate and near-duplicate entity label groups without mutating data."""
    duplicate_groups = _scalar(
        ch,
        "SELECT count() FROM (SELECT address, chain_id, count() AS c "
        "FROM wallet_memory.entity_labels GROUP BY address, chain_id HAVING c > 1)",
    )
    duplicate_row_excess = _scalar(
        ch,
        "SELECT sum(c - 1) FROM (SELECT address, chain_id, count() AS c "
        "FROM wallet_memory.entity_labels GROUP BY address, chain_id HAVING c > 1)",
    )
    case_only_groups = _scalar(
        ch,
        "SELECT count() FROM (SELECT lowerUTF8(address) AS a, chain_id, "
        "uniqExact(address) AS u FROM wallet_memory.entity_labels "
        "WHERE address LIKE '0x%' GROUP BY a, chain_id HAVING u > 1)",
    )
    conflicting_entity_type_groups = _scalar(
        ch,
        "SELECT count() FROM (SELECT address, chain_id FROM wallet_memory.entity_labels "
        "GROUP BY address, chain_id HAVING uniqExact(entity_type) > 1)",
    )
    chain_alias_groups = _scalar(
        ch,
        "SELECT count() FROM (SELECT if(e.address LIKE '0x%', lowerUTF8(e.address), e.address) AS a, "
        "ifNull(ca.canonical, e.chain_id) AS canonical_chain, uniqExact(e.chain_id) AS raw_chains "
        "FROM wallet_memory.entity_labels AS e LEFT JOIN "
        "(SELECT alias, canonical FROM wallet_memory.chain_alias) AS ca ON e.chain_id = ca.alias "
        "GROUP BY a, canonical_chain HAVING raw_chains > 1)",
    )
    sample_rows = _rows(
        ch,
        "SELECT address, chain_id, groupArray(entity_type) AS ets, "
        "groupArray(name) AS names, groupArray(source) AS sources, count() AS c "
        "FROM wallet_memory.entity_labels GROUP BY address, chain_id HAVING c > 1 "
        f"ORDER BY c DESC, address LIMIT {int(limit)}",
    )
    samples = [
        {
            "address": row[0],
            "chain_id": row[1],
            "entity_types": sorted({str(v) for v in row[2]}),
            "names": [str(v) for v in row[3]][:5],
            "sources": sorted({str(v) for v in row[4]}),
            "rows": int(row[5]),
        }
        for row in sample_rows
    ]
    return {
        "duplicate_groups": duplicate_groups,
        "duplicate_row_excess": duplicate_row_excess,
        "case_only_duplicate_groups": case_only_groups,
        "conflicting_entity_type_groups": conflicting_entity_type_groups,
        "chain_alias_duplicate_groups": chain_alias_groups,
        "samples": samples,
        "recommendation": (
            "Dedupe on (normalized_address, canonical_chain); keep one row per source, "
            "prefer risk/sanctioned over unknown, and reconcile btc/bitcoin via chain_alias."
        ),
    }
