"""Promote deduped scan/content feedback into entity_labels with infra guards."""

from __future__ import annotations

import math
from typing import Any

from ._ch import (
    _chain_aliases,
    _insert_rows,
    _norm_address,
    _norm_chain,
    _rows,
)
from ._labels import (
    _existing_labels,
    _is_infra,
    _is_risk,
)

__all__ = ["promote_scan_feedback"]

_INSERT_COLUMNS = [
    "address",
    "chain_id",
    "entity_type",
    "label_type",
    "name",
    "source",
    "provenance",
    "confidence",
    "signals",
    "evidence_tier",
    "confirmations",
    "reversals",
]
_ENTITY_TYPE_MAP = {"exploiter": "malicious"}


def _query_observations(ch: Any, limit: int) -> list[Any]:
    return _rows(
        ch,
        "SELECT if(address LIKE '0x%', lowerUTF8(address), address) AS addr, chain_id, entity_type, "
        "count() AS c, uniqExact(observer) AS observers, uniqExact(evidence) AS evidences, "
        "max(confidence) AS conf, groupUniqArray(observer) AS obs "
        "FROM wallet_memory.entity_observations "
        "WHERE observer NOT IN ('probe', 'growth:pm_recurrence') "
        "AND entity_type IN ('malicious', 'scam', 'mixer', 'sanctioned', 'phishing', 'exploiter') "
        f"GROUP BY addr, chain_id, entity_type ORDER BY c DESC LIMIT {int(limit)}",
    )


def _query_rag(ch: Any, limit: int) -> list[Any]:
    return _rows(
        ch,
        "SELECT address, chain_id, risk_score, name, symbol, source "
        "FROM wallet_memory.rag_scan_labels "
        "WHERE risk_level = 'high' AND source NOT LIKE 'sample:%' "
        f"ORDER BY risk_score DESC LIMIT {int(limit)}",
    )


def _observation_confidence(conf: Any, evidences: Any) -> float:
    return min(0.99, max(float(conf or 0.0), 0.5) + 0.02 * max(int(evidences) - 1, 0))


def _observation_confirmations(observers: Any, evidences: Any) -> int:
    return min(5, int(observers) + int(math.log2(max(int(evidences), 1))) + 1)


def _observation_candidate(
    row: Any, aliases: dict[str, str], min_confidence: float
) -> dict[str, Any] | None:
    raw_addr, raw_chain, raw_type, _count, observers, evidences, conf, obs = row
    chain = _norm_chain(str(raw_chain), aliases)
    addr = _norm_address(str(raw_addr), chain, aliases)
    confidence = _observation_confidence(conf, evidences)
    if not addr or confidence < min_confidence:
        return None
    entity_type = _ENTITY_TYPE_MAP.get(str(raw_type), str(raw_type))
    label_type = str(raw_type)
    confirmations = _observation_confirmations(observers, evidences)
    tier = "E2" if int(evidences) >= 2 else "E3"
    observers_list = sorted(str(v) for v in obs)[:5]
    return {
        "address": addr,
        "chain_id": chain,
        "entity_type": entity_type,
        "label_type": label_type,
        "name": f"scan feedback: {label_type} ({confirmations} confirmations)",
        "source": "scan_feedback:entity_observations",
        "provenance": f"entity_observations observers={','.join(observers_list)} evidences={evidences}",
        "confidence": round(confidence, 3),
        "signals": [
            "source:entity_observations",
            f"evidences:{evidences}",
            *[f"observer:{o}" for o in observers_list],
        ],
        "evidence_tier": tier,
        "confirmations": confirmations,
        "reversals": 0,
    }


def _rag_confidence(risk_score: Any) -> float:
    return min(0.95, max(float(risk_score or 0.0) / 100.0, 0.5))


def _rag_candidate(
    row: Any, aliases: dict[str, str], min_confidence: float
) -> dict[str, Any] | None:
    raw_addr, raw_chain, risk_score, name, symbol, source = row
    chain = _norm_chain(str(raw_chain), aliases)
    addr = _norm_address(str(raw_addr), chain, aliases)
    confidence = _rag_confidence(risk_score)
    if not addr:
        return None
    if confidence < min_confidence:
        return None
    display = str(name or symbol or "high-risk scan result")
    return {
        "address": addr,
        "chain_id": chain,
        "entity_type": "malicious",
        "label_type": "scan_high_risk",
        "name": display,
        "source": "content_feedback:rag_scan_labels",
        "provenance": f"rag_scan_labels source={source} risk_score={risk_score}",
        "confidence": round(confidence, 3),
        "signals": [
            "source:rag_scan_labels",
            f"risk_score:{risk_score}",
            f"origin:{source}",
        ],
        "evidence_tier": "E3",
        "confirmations": 1,
        "reversals": 0,
    }


def _keep_best(
    merged: dict[tuple[str, str, str], dict[str, Any]],
    candidate: dict[str, Any] | None,
) -> None:
    if candidate is None:
        return
    key = (candidate["address"], candidate["chain_id"], candidate["entity_type"])
    current = merged.get(key)
    if current is None or candidate["confidence"] > current["confidence"]:
        merged[key] = candidate


def _collect_candidates(
    obs_rows: list[Any],
    rag_rows: list[Any],
    aliases: dict[str, str],
    min_confidence: float,
) -> list[dict[str, Any]]:
    merged: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in obs_rows:
        _keep_best(merged, _observation_candidate(row, aliases, min_confidence))
    for row in rag_rows:
        _keep_best(merged, _rag_candidate(row, aliases, min_confidence))
    return sorted(
        merged.values(), key=lambda c: (-float(c["confidence"]), c["address"])
    )


def _row_matches_infra(row: dict[str, str]) -> bool:
    return _is_infra(
        row["entity_type"], row["label_type"], row["label_class"], row["name"]
    )


def _row_matches_risk(row: dict[str, str]) -> bool:
    return _is_risk(row["entity_type"], row["label_type"], row["label_class"])


def _partition(
    candidates: list[dict[str, Any]],
    existing: dict[tuple[str, str], list[dict[str, str]]],
) -> tuple[list[dict[str, Any]], int, int]:
    to_insert: list[dict[str, Any]] = []
    skipped_infra = 0
    skipped_existing = 0
    for candidate in candidates:
        rows = existing.get((candidate["address"], candidate["chain_id"]), [])
        if any(_row_matches_infra(row) for row in rows):
            skipped_infra += 1
        elif any(_row_matches_risk(row) for row in rows):
            skipped_existing += 1
        else:
            to_insert.append(candidate)
    return to_insert, skipped_infra, skipped_existing


def _candidate_tuple(c: dict[str, Any]) -> tuple[Any, ...]:
    return (
        c["address"],
        c["chain_id"],
        c["entity_type"],
        c["label_type"],
        c["name"],
        c["source"],
        c["provenance"],
        float(c["confidence"]),
        list(c["signals"]),
        c["evidence_tier"],
        int(c["confirmations"]),
        0,
    )


def _write_candidates(ch: Any, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    tuples = [_candidate_tuple(c) for c in rows]
    return _insert_rows(ch, "wallet_memory.entity_labels", _INSERT_COLUMNS, tuples)


def _sample(c: dict[str, Any]) -> dict[str, Any]:
    return {
        "address": c["address"],
        "chain_id": c["chain_id"],
        "entity_type": c["entity_type"],
        "label_type": c["label_type"],
        "confidence": c["confidence"],
        "source": c["source"],
    }


def promote_scan_feedback(
    ch: Any,
    apply: bool = False,
    min_confidence: float = 0.7,
    limit: int = 5000,
) -> dict[str, Any]:
    """Turn scan/content observations into deduped candidate entity labels."""
    aliases = _chain_aliases(ch)
    obs_rows = _query_observations(ch, limit)
    rag_rows = _query_rag(ch, limit)
    candidates = _collect_candidates(obs_rows, rag_rows, aliases, min_confidence)
    existing = _existing_labels(ch, [c["address"] for c in candidates], aliases)
    to_insert, skipped_infra, skipped_existing = _partition(candidates, existing)
    inserted = _write_candidates(ch, to_insert) if apply else 0
    return {
        "observations_candidates": len(obs_rows),
        "content_candidates": len(rag_rows),
        "deduped_candidates": len(candidates),
        "skipped_infra": skipped_infra,
        "skipped_existing_risk": skipped_existing,
        "would_insert": len(to_insert),
        "inserted": inserted,
        "applied": bool(apply),
        "samples": [_sample(c) for c in to_insert[:5]],
    }
