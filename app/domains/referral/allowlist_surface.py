"""Referral surface validation."""

from __future__ import annotations

from app.domains.referral.allowlist_errors import InvalidAttributionError
from app.domains.referral.constants import SURFACES


def validate_surface(surface: str) -> str:
    if surface not in SURFACES:
        raise InvalidAttributionError("unknown source surface")
    return surface
