"""Errors raised by the referral allowlist."""


class UnknownPartnerError(ValueError):
    """Partner is not in the allowlist."""


class InvalidAttributionError(ValueError):
    """Code, surface or tier failed validation."""
