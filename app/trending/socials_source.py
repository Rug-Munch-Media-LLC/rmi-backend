"""Read token icons/socials for a batch of (chain, token) pairs."""

from __future__ import annotations

from typing import Any

from app.trending.ch_client import query_rows

SQL = """
SELECT chain, token_address, icon_url, website, twitter, telegram, source
FROM wallet_memory.token_socials
WHERE chain IN %(chains)s AND token_address IN %(tokens)s
"""


def fetch_socials(pairs: list[tuple[str, str]]) -> dict[str, dict[str, Any]]:
    """Map ``chain:token`` -> socials row for the requested pairs."""
    if not pairs:
        return {}
    chains = tuple(sorted({chain for chain, _ in pairs}))
    tokens = tuple(sorted({token for _, token in pairs}))
    rows = query_rows(SQL, {"chains": chains, "tokens": tokens})
    return {
        f"{row[0]}:{row[1]}": {
            "icon_url": row[2],
            "website": row[3],
            "twitter": row[4],
            "telegram": row[5],
            "source": row[6],
        }
        for row in rows
    }
