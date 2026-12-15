"""Shared label guards and existing-label lookup for entity-labeling promotions."""

from __future__ import annotations

from typing import Any

from ._ch import (
    INFRA_CLASSES,
    INFRA_ENTITY_TYPES,
    INFRA_LABEL_TYPES,
    RISK_ENTITY_TYPES,
    RISK_LABEL_TYPES,
    _addr_key_sql,
    _norm_address,
    _norm_chain,
    _rows,
)

_BRAND_TOKENS = (
    "binance",
    "coinbase",
    "kraken",
    "okx",
    "bybit",
    "bitget",
    "kucoin",
    "uniswap",
    "sushiswap",
    "raydium",
    "jupiter",
    "permit2",
    "aave",
    "compound",
    "curve",
)
_ROW_FIELDS = (
    "address",
    "chain_id",
    "entity_type",
    "label_class",
    "label_type",
    "name",
    "source",
    "confidence",
)


def _is_infra(entity_type: str, label_type: str, label_class: str, name: str) -> bool:
    if (
        entity_type in INFRA_ENTITY_TYPES
        or label_type in INFRA_LABEL_TYPES
        or label_class in INFRA_CLASSES
    ):
        return True
    lowered = str(name or "").lower()
    return any(token in lowered for token in _BRAND_TOKENS)


def _is_risk(entity_type: str, label_type: str, label_class: str) -> bool:
    return (
        entity_type in RISK_ENTITY_TYPES
        or label_type in RISK_LABEL_TYPES
        or label_class in ("sanctioned", "malicious", "scam", "mixer")
    )


def _fetch_existing_rows(ch: Any, batch: list[str]) -> list[Any]:
    quoted = ", ".join("'" + a.replace("'", "''") + "'" for a in batch)
    return _rows(
        ch,
        "SELECT address, chain_id, entity_type, label_class, label_type, name, source, confidence "
        "FROM wallet_memory.entity_labels FINAL "
        f"WHERE {_addr_key_sql('address')} IN ({quoted})",
    )


def _parse_existing_row(
    row: Any, aliases: dict[str, str]
) -> tuple[str, dict[str, str]]:
    entry = {field: str(row[idx] or "") for idx, field in enumerate(_ROW_FIELDS)}
    addr = _norm_address(str(row[0]), str(row[1]), aliases)
    return addr, entry


def _existing_labels(
    ch: Any, addresses: list[str], aliases: dict[str, str]
) -> dict[tuple[str, str], list[dict[str, str]]]:
    """Fetch existing labels for candidate addresses in bounded batches."""
    existing: dict[tuple[str, str], list[dict[str, str]]] = {}
    unique = sorted(set(addresses))
    for start in range(0, len(unique), 500):
        batch = unique[start : start + 500]
        for row in _fetch_existing_rows(ch, batch):
            addr, entry = _parse_existing_row(row, aliases)
            key = (addr, _norm_chain(entry["chain_id"], aliases))
            existing.setdefault(key, []).append(entry)
    return existing
