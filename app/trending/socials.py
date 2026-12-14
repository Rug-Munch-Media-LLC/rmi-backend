"""Token socials/icons overlay for trending items.

Icons and links come from ``wallet_memory.token_socials`` (populated from
Dexscreener metadata by the lite-chain-indexer producer). A token with no row
keeps the branded fallback and its ``null_reasons`` entries: socials are never
guessed, and a non-https URL is never surfaced.
"""

from __future__ import annotations

from typing import Any


def _https(value: Any) -> str | None:
    url = str(value or "").strip()
    return url if url.startswith("https://") else None


def _overlay(item: dict[str, Any], row: dict[str, Any]) -> bool:
    """Apply one stored row to one item; True when anything usable landed."""
    icon = _https(row.get("icon_url"))
    if icon:
        item["icon_url"] = icon
        item["icon_source"] = str(row.get("source") or "dexscreener")
    found = False
    for field in ("website", "twitter", "telegram"):
        value = _https(row.get(field))
        if value:
            item[field] = value
            item["null_reasons"].pop(field, None)
            found = True
    return bool(icon) or found


def apply_socials(
    items: dict[str, dict[str, Any]], socials: dict[str, dict[str, Any]]
) -> int:
    """Overlay icon/social fields from stored metadata; returns items enriched."""
    enriched = 0
    for item in items.values():
        row = socials.get(f"{item['chain']}:{item['token']}")
        if row and _overlay(item, row):
            enriched += 1
    return enriched
