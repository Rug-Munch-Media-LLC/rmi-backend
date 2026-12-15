"""Referral attribution constants — one source of truth for surfaces, tiers, venues.

Every outbound affiliate link is generated from the single ``VENUES`` table
below (or its derived ``PARTNER_TARGETS``). Codes are public referral slugs,
never credentials.

Verified link mechanics (checked 2026-12-14 against live hosts/docs):

* GMGN — code rides the token path: ``/{chain}/token/{code}_{mint}``
  (docs.gmgn.ai/index/referral-link.md).
* Jupiter — Solana-only. Attribution is the on-chain ``referralAccount``
  passed to the Swap API (50 bps); the web link is the plain swap route and
  MUST NOT carry a fake ``?ref=`` query (jup.ag ignores it).
* Padre — ``?rk={code}`` read by Padre's root capture hook; chain slug enum is
  sol/eth/bsc/base (trade.padre.gg).
* Axiom — signup/handle attribution ``?ref=crmuncher`` (no verified token URL).
* Banana Gun — Telegram bot start payload ``t.me/BananaGun_bot?start=rugmunch``
  (``t.me/BananaGunBot`` is the community chat, not the bot).
* OdinBot — Telegram bot start payload on the Thor bot:
  ``t.me/ThorSolana_bot?start=x5pyi0`` (``t.me/OdinBot`` is an unrelated bot).
* Hyperliquid — referral link is code-scoped: ``/join/{code}``.
"""

from __future__ import annotations

SURFACES: frozenset[str] = frozenset(
    {"scan_quick", "scan_deep", "bot", "content", "frontend"}
)
TIERS: frozenset[str] = frozenset({"anonymous", "free", "pro", "enterprise"})
DEFAULT_TIER: str = "anonymous"

#: Public referral codes per venue (not secrets).
PARTNER_CODES: dict[str, str] = {
    "gmgn": "rugmunch",
    "banana": "rugmunch",
    "axiom": "crmuncher",
    "odin": "x5pyi0",
    "padre": "crm",
    "hyperliquid": "rugmunch",
}

#: Jupiter on-chain referral accounts (public addresses, tier-scoped).
JUPITER_REFERRAL_ACCOUNTS: dict[str, str] = {
    "standard": "8ouwE3sx6im8pDVwKRZ6n2QNjZwLmrBQ1XTiHhsXge39",
    "ultra": "Dkrbs5cWeaVspAbCHUM4ds6kJdZeuJkgmaje9w9Urtfh",
}

#: Canonical venue table — the ONLY place affiliate links are defined.
#: ``token_url`` is ``None`` where no vendor-verified token route exists.
#: ``priority`` is the deterministic ranking order (lower wins) after the
#: token-specific preference documented in ``links.py``.
VENUES: tuple[dict[str, object], ...] = (
    {
        "key": "gmgn",
        "label": "GMGN",
        "code": PARTNER_CODES["gmgn"],
        "chains": (
            "solana",
            "ethereum",
            "bsc",
            "base",
            "arbitrum",
            "tron",
            "blast",
            "monad",
            "robinhood",
        ),
        "slugs": {
            "solana": "sol",
            "ethereum": "eth",
            "bsc": "bsc",
            "base": "base",
            "arbitrum": "arbitrum",
            "tron": "tron",
            "blast": "blast",
            "monad": "monad",
            "robinhood": "robinhood",
        },
        "token_url": "https://gmgn.ai/{slug}/token/{code}_{token}",
        "entry_url": "https://gmgn.ai/",
        "token_specific": True,
        "attribution": "in-url-referral-code",
        "revenue_share": "40%",
        "priority": 10,
    },
    {
        "key": "jupiter",
        "label": "Jupiter",
        "code": None,
        "chains": ("solana",),
        "slugs": {"solana": "SOL"},
        "token_url": "https://jup.ag/swap/SOL-{token}",
        "entry_url": "https://jup.ag/swap/SOL-USDC",
        "token_specific": True,
        "attribution": "referral_account",
        "revenue_share": "50 bps",
        "priority": 20,
    },
    {
        "key": "padre",
        "label": "Padre",
        "code": PARTNER_CODES["padre"],
        "chains": ("solana", "bsc", "base"),
        "slugs": {"solana": "solana", "bsc": "bsc", "base": "base"},
        "token_url": "https://trade.padre.gg/trade/{slug}/{token}?rk={code}",
        "entry_url": "https://trade.padre.gg/rk/{code}",
        "token_specific": True,
        "attribution": "in-url-referral-code",
        "revenue_share": "35%",
        "priority": 30,
    },
    {
        "key": "banana",
        "label": "Banana Gun",
        "code": PARTNER_CODES["banana"],
        "chains": (
            "solana",
            "ethereum",
            "bsc",
            "base",
            "robinhood",
            "megaeth",
            "stable",
            "arc",
        ),
        "slugs": {},
        "token_url": None,
        "entry_url": "https://t.me/BananaGun_bot?start={code}",
        "token_specific": False,
        "attribution": "start-payload",
        "revenue_share": "40%",
        "priority": 40,
    },
    {
        "key": "axiom",
        "label": "Axiom",
        "code": PARTNER_CODES["axiom"],
        "chains": ("solana", "bsc"),
        "slugs": {},
        "token_url": None,
        "entry_url": "https://axiom.trade/?ref={code}",
        "token_specific": False,
        "attribution": "signup-cookie",
        "revenue_share": "30%",
        "priority": 50,
    },
    {
        "key": "odin",
        "label": "OdinBot",
        "code": PARTNER_CODES["odin"],
        "chains": ("solana", "ethereum", "bsc", "base", "robinhood", "arc"),
        "slugs": {},
        "token_url": None,
        "entry_url": "https://t.me/ThorSolana_bot?start={code}",
        "token_specific": False,
        "attribution": "start-payload",
        "revenue_share": "40%",
        "priority": 60,
    },
    {
        "key": "hyperliquid",
        "label": "Hyperliquid",
        "code": PARTNER_CODES["hyperliquid"],
        "chains": ("hyperliquid",),
        "slugs": {},
        "token_url": None,
        "entry_url": "https://app.hyperliquid.xyz/join/{code}",
        "token_specific": False,
        "attribution": "referral-join-code",
        "revenue_share": "50 bps",
        "priority": 70,
    },
)

# Allowlist: partner key -> https entry URL template, derived from VENUES so
# there is ONE source of truth. A partner NOT in this map can never be
# redirected to; we never take a URL from the caller, only a key.
PARTNER_TARGETS: dict[str, str] = {
    str(venue["key"]): str(venue["entry_url"]) for venue in VENUES
}

# Attribution codes are opaque referral slugs (axiom keeps a leading @).
CODE_PATTERN: str = r"^@?[A-Za-z0-9_-]{1,64}$"
CLICK_RETENTION_DAYS: int = 400
