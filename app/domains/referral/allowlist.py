"""Partner allowlist resolution — the only place outbound referral URLs are built."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from app.domains.referral.constants import (
    CODE_PATTERN,
    DEFAULT_TIER,
    PARTNER_CODES,
    PARTNER_TARGETS,
    SURFACES,
    TIERS,
    VENUES,
)

_CODE_RE = re.compile(CODE_PATTERN)
_VENUE_BY_KEY: dict[str, dict[str, Any]] = {str(v["key"]): v for v in VENUES}
_ALLOWED_HOSTS: frozenset[str] = frozenset(
    host
    for url in [
        *PARTNER_TARGETS.values(),
        *(str(v.get("token_url") or "") for v in VENUES),
    ]
    if (host := urlsplit(url.replace("{token}", "x")).hostname)
)

#: Chain names accepted in the tracked redirect so a caller cannot inject a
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


class UnknownPartnerError(ValueError):
    """Partner is not in the allowlist."""


class InvalidAttributionError(ValueError):
    """Code, surface or tier failed validation."""


def validate_code(code: str) -> str:
    """Reject anything but an opaque referral slug (no URLs, no traversal)."""
    if not isinstance(code, str) or not _CODE_RE.match(code):
        raise InvalidAttributionError("invalid referral code")
    return code


def validate_surface(surface: str) -> str:
    if surface not in SURFACES:
        raise InvalidAttributionError("unknown source surface")
    return surface


def validate_tier(tier: str | None) -> str:
    candidate = (tier or DEFAULT_TIER).strip().lower()
    if candidate not in TIERS:
        raise InvalidAttributionError("unknown tier")
    return candidate


def validate_token(token: str) -> str:
    """A token parameter is an address shape, never free text (no open redirect)."""
    if not token or not (_SOL_RE.match(token) or _EVM_RE.match(token)):
        raise InvalidAttributionError("invalid token address")
    return token


def validate_chain(chain: str) -> str:
    if chain.lower() not in KNOWN_CHAINS:
        raise InvalidAttributionError("unknown chain")
    return chain.lower()


def venue_for(partner: str) -> dict[str, Any]:
    """Look up one venue row in the canonical table."""
    venue = _VENUE_BY_KEY.get(partner)
    if venue is None:
        raise UnknownPartnerError(partner)
    return venue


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


def _canonical_chain(chain: str) -> str:
    value = (chain or "").strip().lower()
    return _CHAIN_ALIASES.get(value, value)


def token_url_for(venue: dict[str, Any], token: str, chain: str) -> str | None:
    """Token-specific venue URL when the vendor documents that route."""
    template = venue.get("token_url")
    if not template or not token:
        return None
    slugs = venue.get("slugs") or {}
    slug = slugs.get(_canonical_chain(chain)) if isinstance(slugs, dict) else None
    if slug is None:
        return None
    code = str(venue.get("code") or PARTNER_CODES.get(str(venue["key"]), "")).lstrip(
        "@"
    )
    return str(template).format(token=token, slug=slug, code=code)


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
    venue = venue_for(partner)
    entry = PARTNER_TARGETS.get(partner)
    if entry is None:
        raise UnknownPartnerError(partner)
    safe_code = validate_code(code)
    token_url = None
    if token and chain:
        validate_token(token)
        validate_chain(chain)
        token_url = token_url_for(venue, token, chain)
    target = token_url or entry
    url = target.replace("{code}", safe_code.lstrip("@"))
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in _ALLOWED_HOSTS:
        raise UnknownPartnerError(partner)
    return url
