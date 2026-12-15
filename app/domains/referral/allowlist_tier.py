"""Referral tier validation."""

from __future__ import annotations

from app.domains.referral.allowlist_errors import InvalidAttributionError
from app.domains.referral.constants import DEFAULT_TIER, TIERS


def validate_tier(tier: str | None) -> str:
    candidate = (tier or DEFAULT_TIER).strip().lower()
    if candidate not in TIERS:
        raise InvalidAttributionError("unknown tier")
    return candidate
