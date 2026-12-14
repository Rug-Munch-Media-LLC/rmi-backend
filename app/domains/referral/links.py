"""Chain-aware affiliate links — the ONE public entry point for outbound venues.

Every URL is generated from :data:`app.domains.referral.constants.VENUES`;
no caller supplies a URL and no code invents a ``?ref=`` parameter. A venue
only appears when it serves the token's chain. Token-specific venues (GMGN,
Jupiter, Padre) rank ahead of entry-only venues, then by ``priority``.
"""

from __future__ import annotations

import re
from typing import Any

from app.domains.referral.constants import JUPITER_REFERRAL_ACCOUNTS, VENUES

_SOL_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
_EVM_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
_ALIASES = {
    "sol": "solana",
    "eth": "ethereum",
    "mainnet": "ethereum",
    "bnb": "bsc",
    "binance": "bsc",
    "arb": "arbitrum",
    "matic": "polygon",
    "op": "optimism",
    "avax": "avalanche",
    "hl": "hyperliquid",
}


def _canonical_chain(chain: object) -> str:
    value = str(chain or "").strip().lower()
    return _ALIASES.get(value, value)


def _usable(chain: str, limit: int) -> bool:
    return bool(chain) and limit > 0


def _field(venue: dict[str, Any], name: str) -> str:
    return str(venue.get(name) or "")


def _slug_for(venue: dict[str, Any], chain: str) -> str:
    slugs = venue.get("slugs")
    return str(slugs.get(chain, "")) if isinstance(slugs, dict) else ""


def _addr_ok(token: str, chain: str) -> bool:
    pattern = _SOL_RE if chain == "solana" else _EVM_RE
    return bool(pattern.match(token)) if token else False


def _format(template: str, venue: dict[str, Any], token: str, slug: str) -> str:
    code = _field(venue, "code").lstrip("@")
    return template.format(token=token, slug=slug, code=code)


def _pick_template(
    venue: dict[str, Any], slug: str, token: str, chain: str
) -> tuple[str, bool]:
    specific = bool(venue.get("token_url")) and bool(slug) and _addr_ok(token, chain)
    return _field(venue, "token_url" if specific else "entry_url"), specific


def _url_for(venue: dict[str, Any], chain: str, token: str) -> tuple[str, bool]:
    slug = _slug_for(venue, chain)
    template, specific = _pick_template(venue, slug, token, chain)
    if not template:
        return "", False
    return _format(template, venue, token if specific else "", slug), specific


def _rank(venue: dict[str, Any], specific: bool) -> tuple[int, int]:
    return (0 if specific else 1, int(venue.get("priority") or 0))


def _row(
    venue: dict[str, Any], chain: str, token: str
) -> tuple[tuple[int, int], dict[str, str | None]] | None:
    url, specific = _url_for(venue, chain, token)
    if not url:
        return None
    key = _field(venue, "key")
    row: dict[str, str | None] = {
        "venue": key,
        "label": _field(venue, "label") or key,
        "url": url,
        "attribution": _field(venue, "attribution"),
        "code": _field(venue, "code").lstrip("@") or None,
        "referral_account": JUPITER_REFERRAL_ACCOUNTS.get("standard")
        if key == "jupiter"
        else None,
    }
    return _rank(venue, specific), row


def _rows_for(
    chain: str, token: str
) -> list[tuple[tuple[int, int], dict[str, str | None]]]:
    venues = (v for v in VENUES if chain in tuple(v.get("chains") or ()))
    return [row for row in (_row(v, chain, token) for v in venues) if row is not None]


def affiliate_links(
    token: str = "", chain: str = "", limit: int = 3
) -> list[dict[str, str | None]]:
    """Top-N chain-aware affiliate links for a token, ranked deterministically.

    ``token`` is a mint/contract address; when it is absent or does not match
    the chain's address shape the venue entry URL is used instead. Jupiter
    carries ``referral_account`` for on-chain Swap API attribution and never a
    fake ``?ref=`` query. Unknown chain or ``limit <= 0`` returns ``[]``.
    """
    canonical = _canonical_chain(chain)
    if not _usable(canonical, limit):
        return []
    ranked = sorted(_rows_for(canonical, str(token or "").strip()))
    return [row for _, row in ranked[:limit]]
