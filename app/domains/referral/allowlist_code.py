"""Referral code validation — an opaque slug, never a URL."""

from __future__ import annotations

import re

from app.domains.referral.allowlist_errors import InvalidAttributionError
from app.domains.referral.constants import CODE_PATTERN

_CODE_RE = re.compile(CODE_PATTERN)


def validate_code(code: str) -> str:
    """Reject anything but an opaque referral slug (no URLs, no traversal)."""
    if not isinstance(code, str) or not _CODE_RE.match(code):
        raise InvalidAttributionError("invalid referral code")
    return code
