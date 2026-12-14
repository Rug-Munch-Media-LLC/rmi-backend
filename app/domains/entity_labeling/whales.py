"""Promote Polymarket/HL whale, insider and watched-entity labels into entity_labels.

One public function: ``promote_whale_labels``. Every candidate carries its
evidence, confidence and dedupe key; a dry run reports exactly what would be
written and never mutates ClickHouse.
"""

from __future__ import annotations

from typing import Any

from ._ch import _chain_aliases, _classify_actor
from ._labels import _existing_labels
from ._whale_queries import _collect_rows
from ._whale_sources import (
    _entity_candidate,
    _hl_bet_candidate,
    _hl_trade_candidate,
    _observation_candidate,
    _pm_candidate,
    _wallet_entity_candidate,
)
from ._whales_common import (
    _merge_one,
    _partition,
    _sample,
    _sanctions_rows,
    _wallet_label_rows,
    _write_candidates,
)


def _merge_rows(
    merged: dict[tuple[str, str], dict[str, Any]],
    rows: list[Any],
    mapper: Any,
) -> None:
    for row in rows:
        _merge_one(merged, mapper(row))


def _collect(
    ch: Any,
    aliases: dict[str, str],
    min_confidence: float,
    limit: int,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    rows = _collect_rows(ch, min_confidence, limit)
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    mappers = (
        ("pm", lambda row: _pm_candidate(row, aliases)),
        ("hl_bets", _hl_bet_candidate),
        ("hl_trades", _hl_trade_candidate),
        ("watched", lambda row: _observation_candidate(row, aliases, min_confidence)),
        ("candidates", lambda row: _entity_candidate(row, aliases, min_confidence)),
        (
            "wallet_entities",
            lambda row: _wallet_entity_candidate(row, aliases, min_confidence),
        ),
    )
    for name, mapper in mappers:
        _merge_rows(merged, rows[name], mapper)
    counts = {f"{name}_rows": len(rows[name]) for name in rows}
    candidates = sorted(
        merged.values(), key=lambda c: (-float(c["confidence"]), c["address"])
    )
    return candidates, counts


def _wallet_map(wallet_rows: list[Any]) -> dict[str, list[str]]:
    wallet_map: dict[str, list[str]] = {}
    for row in wallet_rows:
        wallet_map.setdefault(str(row[0]), []).append(str(row[1] or ""))
    return wallet_map


def _sanction_entries(sanction_rows: list[Any]) -> list[dict[str, str]]:
    return [
        {
            "address": str(row[0]),
            "name": str(row[1] or ""),
            "program": str(row[2] or ""),
            "actor": _classify_actor(str(row[1] or ""), str(row[2] or "")),
        }
        for row in sanction_rows
    ]


def _apply_corroboration(
    candidate: dict[str, Any], wallet_map: dict[str, list[str]]
) -> None:
    subtypes = wallet_map.get(candidate["address"])
    if not subtypes:
        return
    extra = [f"corroborated:wallet_labels:{s}" for s in sorted(set(subtypes)) if s]
    current = list(candidate["signals"])
    candidate["signals"] = current + [s for s in extra if s not in current]
    candidate["evidence_tier"] = "E3"
    candidate["confidence"] = round(min(0.95, float(candidate["confidence"]) + 0.01), 3)


def _attest(
    ch: Any,
    candidates: list[dict[str, Any]],
    aliases: dict[str, str],
) -> tuple[
    dict[tuple[str, str], list[dict[str, str]]],
    dict[str, list[str]],
    list[dict[str, str]],
]:
    addresses = sorted({c["address"] for c in candidates})
    existing = _existing_labels(ch, addresses, aliases)
    wallet_map = _wallet_map(_wallet_label_rows(ch, addresses))
    sanctions = _sanction_entries(_sanctions_rows(ch, addresses))
    return existing, wallet_map, sanctions


def _report(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_counts": state["counts"],
        "deduped_candidates": len(state["candidates"]),
        "wallet_labels_matched": len(state["wallet_map"]),
        "actor_overlaps": state["sanctions"][:10],
        "skipped": state["skipped"],
        "would_insert": len(state["to_insert"]),
        "inserted": state["inserted"],
        "applied": bool(state["apply"]),
        "samples": [_sample(c) for c in state["to_insert"][:10]],
    }


def promote_whale_labels(
    ch: Any,
    apply: bool = False,
    min_confidence: float = 0.75,
    limit: int = 2000,
) -> dict[str, Any]:
    """Build, dedupe and optionally persist whale/insider/watched entity labels."""
    aliases = _chain_aliases(ch)
    candidates, counts = _collect(ch, aliases, min_confidence, limit)
    existing, wallet_map, sanctions = _attest(ch, candidates, aliases)
    for candidate in candidates:
        _apply_corroboration(candidate, wallet_map)
    sanction_addrs = {row["address"] for row in sanctions}
    to_insert, skipped = _partition(candidates, existing, sanction_addrs)
    inserted = _write_candidates(ch, to_insert) if apply else 0
    return _report(
        {
            "counts": counts,
            "candidates": candidates,
            "wallet_map": wallet_map,
            "sanctions": sanctions,
            "skipped": skipped,
            "to_insert": to_insert,
            "inserted": inserted,
            "apply": apply,
        }
    )
