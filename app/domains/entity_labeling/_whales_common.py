"""Private helpers for promoting whale, insider and watched-entity labels."""

from __future__ import annotations

from typing import Any

from ._ch import _insert_rows, _norm_address, _norm_chain, _rows
from ._labels import _is_infra, _is_risk

INSERT_COLUMNS = [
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
    "label_class",
]
CHAIN_FOLD = {"polymarket": "polygon"}
PRIORITY = {
    "insider_candidate": 5,
    "hyperliquid_whale": 4,
    "prediction_recurring_operator": 3,
    "prediction_whale": 2,
    "watched_entity": 1,
}


def _num(value: Any) -> float:
    return float(value) if value is not None else 0.0


def _int(value: Any) -> int:
    return int(value) if value is not None else 0


def _safe_address(address: Any, chain: str, aliases: dict[str, str]) -> str:
    chain_n = _norm_chain(chain, aliases)
    norm = _norm_address(str(address), chain_n, aliases)
    return norm if norm.startswith("0x") and len(norm) == 42 else ""


def _quoted_batches(addresses: list[str], size: int = 500) -> list[str]:
    return [
        ", ".join("'" + a.replace("'", "''") + "'" for a in addresses[i : i + size])
        for i in range(0, len(addresses), size)
    ]


def _wallet_label_rows(ch: Any, addresses: list[str]) -> list[Any]:
    rows: list[Any] = []
    for quoted in _quoted_batches(addresses):
        rows.extend(
            _rows(
                ch,
                "SELECT address, label_subtype, confidence FROM wallet_memory.wallet_labels "
                f"WHERE address IN ({quoted}) AND source = 'polymarket_activity'",
            )
        )
    return rows


def _sanctions_rows(ch: Any, addresses: list[str]) -> list[Any]:
    rows: list[Any] = []
    for quoted in _quoted_batches(addresses):
        rows.extend(
            _rows(
                ch,
                "SELECT address_lower, name, program FROM wallet_memory.sanctions_crypto "
                f"WHERE address_lower IN ({quoted})",
            )
        )
    return rows


def _new_candidate(spec: dict[str, Any]) -> dict[str, Any]:
    return {
        "address": spec["address"],
        "chain_id": CHAIN_FOLD.get(str(spec["chain"]), str(spec["chain"])),
        "entity_type": "wallet",
        "label_type": spec["label_type"],
        "name": spec["name"],
        "source": spec["source"],
        "provenance": spec["provenance"],
        "confidence": round(min(0.95, float(spec["confidence"])), 3),
        "signals": list(spec["signals"]),
        "evidence_tier": spec["tier"],
        "confirmations": int(spec.get("confirmations", 1)),
        "reversals": 0,
        "label_class": "wallet",
    }


def _rule_priority(label_type: str) -> int:
    return PRIORITY.get(label_type, 0)


def _merge_into(current: dict[str, Any], incoming: dict[str, Any]) -> None:
    cur_signals = list(current["signals"])
    current["signals"] = cur_signals + [
        s for s in incoming["signals"] if s not in cur_signals
    ]
    if incoming["source"] == current["source"]:
        return
    current["confirmations"] = min(5, _int(current["confirmations"]) + 1)
    if _rule_priority(incoming["label_type"]) > _rule_priority(current["label_type"]):
        current["label_type"] = incoming["label_type"]
        current["source"] = incoming["source"]
        current["provenance"] = incoming["provenance"]
        current["name"] = incoming["name"]
    current["confidence"] = round(
        min(
            0.95,
            max(float(current["confidence"]), float(incoming["confidence"])) + 0.02,
        ),
        3,
    )
    current["evidence_tier"] = "E3"


def _merge_one(
    merged: dict[tuple[str, str], dict[str, Any]],
    candidate: dict[str, Any] | None,
) -> None:
    if candidate is None:
        return
    key = (candidate["address"], candidate["chain_id"])
    current = merged.get(key)
    if current is None:
        merged[key] = candidate
    else:
        _merge_into(current, candidate)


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
        c["label_class"],
    )


def _write_candidates(ch: Any, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    tuples = [_candidate_tuple(c) for c in rows]
    return _insert_rows(ch, "wallet_memory.entity_labels", INSERT_COLUMNS, tuples)


def _sample(c: dict[str, Any]) -> dict[str, Any]:
    return {
        "address": c["address"],
        "chain_id": c["chain_id"],
        "label_type": c["label_type"],
        "confidence": c["confidence"],
        "evidence_tier": c["evidence_tier"],
        "source": c["source"],
    }


def _row_infra(row: dict[str, str]) -> bool:
    return _is_infra(
        row["entity_type"], row["label_type"], row["label_class"], row["name"]
    )


def _row_risk(row: dict[str, str]) -> bool:
    return _is_risk(row["entity_type"], row["label_type"], row["label_class"])


def _row_existing(candidate: dict[str, Any], row: dict[str, str]) -> bool:
    return (
        row["source"] == candidate["source"]
        or row["label_type"] == candidate["label_type"]
    )


def _skip_reason(
    candidate: dict[str, Any],
    rows: list[dict[str, str]],
    sanction_addrs: set[str],
) -> str:
    if candidate["address"] in sanction_addrs:
        return "actor_overlap"
    if any(_row_infra(row) for row in rows):
        return "infra"
    if any(_row_risk(row) for row in rows):
        return "risk"
    if any(_row_existing(candidate, row) for row in rows):
        return "existing"
    return ""


def _partition(
    candidates: list[dict[str, Any]],
    existing: dict[tuple[str, str], list[dict[str, str]]],
    sanction_addrs: set[str],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    skipped = {"actor_overlap": 0, "infra": 0, "risk": 0, "existing": 0}
    to_insert: list[dict[str, Any]] = []
    for candidate in candidates:
        key = (candidate["address"], candidate["chain_id"])
        reason = _skip_reason(candidate, existing.get(key, []), sanction_addrs)
        if reason:
            skipped[reason] += 1
        else:
            to_insert.append(candidate)
    return to_insert, skipped
