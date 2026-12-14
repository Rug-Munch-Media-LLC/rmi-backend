"""Partner allowlist resolution — the only place outbound referral URLs are built.

Re-export hub only: each rule lives in its own single-purpose module and this
module keeps the historical import path stable for callers.
"""

from __future__ import annotations

from app.domains.referral.allowlist_code import validate_code
from app.domains.referral.allowlist_errors import (
    InvalidAttributionError,
    UnknownPartnerError,
)
from app.domains.referral.allowlist_resolve import (
    KNOWN_CHAINS,
    resolve_partner_url,
)
from app.domains.referral.allowlist_surface import validate_surface
from app.domains.referral.allowlist_tier import validate_tier

__all__ = [
    "KNOWN_CHAINS",
    "InvalidAttributionError",
    "UnknownPartnerError",
    "resolve_partner_url",
    "validate_code",
    "validate_surface",
    "validate_tier",
]
