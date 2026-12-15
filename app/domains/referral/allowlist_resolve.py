"""Partner URL resolution — the single public entry point for allowlisted redirects."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from app.domains.referral.allowlist_code import validate_code
from app.domains.referral.allowlist_errors import (
    InvalidAttributionError,
    UnknownPartnerError,
)
from app.domains.referral.constants import (
    PARTNER_CODES,
    PARTNER_TARGETS,
    VENUES,
)

#: Chain names accepted in the tracked redirect so a caller cannot inject an
#: arbitrary path segment into a partner URL.
KNOWN_CHAINS: frozenset[str] = frozenset(
    {
        "solana",
        "sol",
        "ethereum",
        "eth",
        "mainnet",
        "bsc",
        "bnb",
        "binance",
        "base",
        "arbitrum",
        "arb",
        "polygon",
        "matic",
        "optimism",
        "op",
        "avalanche",
        "avax",
        "tron",
        "blast",
        "monad",
        "robinhood",
        "rh",
        "megaeth",
        "stable",
        "arc",
        "hyperliquid",
    }
)
_SOL_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
_EVM_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
_CHAIN_ALIASES = {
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


def _venue_by_key() -> dict[str, dict[str, Any]]:
    return {str(v["key"]): v for v in VENUES}


def _host_of(url: str) -> str | None:
    return urlsplit(url.replace("{token}", "x")).hostname


def _allowed_hosts() -> frozenset[str]:
    urls = [
        *(str(venue.get("token_url") or "") for venue in VENUES),
        *PARTNER_TARGETS.values(),
    ]
    return frozenset(host for url in urls if (host := _host_of(url)))


_VENUE_BY_KEY: dict[str, dict[str, Any]] = _venue_by_key()
_ALLOWED_HOSTS: frozenset[str] = _allowed_hosts()


def _validate_token(token: str) -> str:
    """A token parameter is an address shape, never free text (no open redirect)."""
    if not token or not (_SOL_RE.match(token) or _EVM_RE.match(token)):
        raise InvalidAttributionError("invalid token address")
    return token


def _validate_chain(chain: str) -> str:
    value = chain.lower()
    if value not in KNOWN_CHAINS:
        raise InvalidAttributionError("unknown chain")
    return value


def _canonical_chain(chain: str) -> str:
    value = (chain or "").strip().lower()
    return _CHAIN_ALIASES.get(value, value)


def _venue_for(partner: str) -> dict[str, Any]:
    venue = _VENUE_BY_KEY.get(partner)
    if venue is None:
        raise UnknownPartnerError(partner)
    return venue


def _entry_for(partner: str) -> str:
    entry = PARTNER_TARGETS.get(partner)
    if entry is None:
        raise UnknownPartnerError(partner)
    return entry


def _venue_code(venue: dict[str, Any]) -> str:
    raw = venue.get("code") or PARTNER_CODES.get(str(venue["key"]), "")
    return str(raw).lstrip("@")


def _slug_for(venue: dict[str, Any], chain: str) -> str | None:
    slugs = venue.get("slugs")
    if not isinstance(slugs, dict):
        return None
    slug = slugs.get(_canonical_chain(chain))
    return None if slug is None else str(slug)


def _token_url_for(venue: dict[str, Any], token: str, chain: str) -> str | None:
    template = venue.get("token_url")
    if not template or not token:
        return None
    slug = _slug_for(venue, chain)
    if slug is None:
        return None
    return str(template).format(token=token, slug=slug, code=_venue_code(venue))


def _target_for(
    venue: dict[str, Any],
    entry: str,
    safe_code: str,
    token: str,
    chain: str,
) -> str:
    token_url = ""
    if token and chain:
        _validate_token(token)
        _validate_chain(chain)
        token_url = _token_url_for(venue, token, chain) or ""
    target = token_url or entry
    return target.replace("{code}", safe_code.lstrip("@"))


def _ensure_allowed(url: str, partner: str) -> None:
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in _ALLOWED_HOSTS:
        raise UnknownPartnerError(partner)


def resolve_partner_url(
    partner: str, code: str, *, token: str = "", chain: str = ""
) -> str:
    """Build the redirect target for an allowlisted partner.

    Unknown partner -> UnknownPartnerError (404 at the edge). The result is
    re-checked for scheme/host immediately before being returned, so a bad
    constant can never become an open redirect. When ``token`` and ``chain``
    are supplied and the venue has a verified token route, the redirect lands
    on that exact token with our code; otherwise the entry URL is used.
    """
    venue = _venue_for(partner)
    entry = _entry_for(partner)
    safe_code = validate_code(code)
    url = _target_for(venue, entry, safe_code, token, chain)
    _ensure_allowed(url, partner)
    return url
