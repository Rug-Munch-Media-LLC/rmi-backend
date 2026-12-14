# Current task evidence

## Task
Finish the top-3 affiliate link system for scan outputs and API responses
(chain-aware venues; Jupiter referralAccount, GMGN rugmunch_<mint>, Padre
rk=crm, Banana/Odin/Thor start codes, Hyperliquid rugmunch; no invented ?ref=).

## Files in scope
- `app/domains/referral/constants.py` (VENUES table, Padre full-chain slug)
- `app/domains/referral/allowlist.py` (token/chain validation, token URLs)
- `app/domains/referral/links.py` (new, one public function `affiliate_links`)
- `app/routers/unified_scanner_router.py` (`_format_scan_response`)
- `app/routers/token_page.py`
- `app/routers/bot_api.py`
- `app/domains/telegram/scan_card.py`
- `app/domains/telegram/alert_hooks.py`
- `app/domains/telegram/premium/render.py`, `premium/delta.py`
- `app/domains/alerts/scan_delivery.py`, `alerts/telegram_transport.py`
- `app/domains/premium/export.py`
- `tests/domains/referral/test_referral_attribution.py`
- `tests/unit/domain/scanner/test_scan_response_format.py`

## Commands and results
- `python3 scripts/quality_gate.py --repo . --mode new-code --base HEAD`: PASS (blocking 0)
- `python3 scripts/check-structure.py --repo .`: PASS
- `python3 scripts/check-antipatterns.py --repo .`: PASS
- `python3 scripts/check-monkeypatch.py --repo .`: PASS
- `pytest tests/domains/referral tests/unit/domains/test_premium_scan_card.py tests/unit/domains/premium tests/unit/domain/scanner/test_scan_response_format.py tests/unit/core/test_scan_delivery.py tests/test_telegram_transport.py -q`: 122 passed
- `ruff check` on changed files: no new findings over HEAD baseline
- Rendered sample (SOL mint 7xKX…): GMGN `https://gmgn.ai/sol/token/rugmunch_<mint>`,
  Jupiter `https://jup.ag/swap/SOL-<mint>` + `referral_account`, Padre
  `https://trade.padre.gg/trade/solana/<mint>?rk=crm`

## Residual risk
- Axiom remains `https://axiom.trade/?ref=crmuncher` (vendor-verified signup
  attribution, no token-specific URL); it ranks below token-specific venues.
- Jupiter `referralAccount` is provided for Swap API callers, not embedded in a URL.

## Structural gate fix (pre-push new-code)
- Split `allowlist.py` into single-purpose modules (`allowlist_code`, `allowlist_surface`,
  `allowlist_tier`, `allowlist_resolve`, `allowlist_errors`); `allowlist.py` is a re-export hub.
- Extracted private helpers in `scan_delivery.py`, `telegram_transport.py`, `export.py`,
  `delta.py`, `scan_card.py`; flattened test functions. No behaviour change.
- `quality_gate --base c73b5bdb5 --mode new-code`: PASS (blocking 0).
- `pytest ... -q`: 124 passed. `ruff check` on touched files: only pre-existing BLE001.
