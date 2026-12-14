"""SENTINEL — Enhanced Pump.fun Wallet PnL Analyzer.

THIN ADAPTER. Canonical source: ``rugmunch_scanner.detectors.pumpfun_enhanced``.
The implementation lives in the private rugmunch-scanner repo; this module only
preserves the backward-compatible ``app.domains.scanners.pumpfun_enhanced``
import path. All public symbols are re-exported explicitly.

There is no behavioural delta: the previous copy was AST-identical to the
canonical module apart from relative-to-absolute import paths and one collapsed
ternary (see docs/SCANNER-ADAPTERS.md). Converting it to a re-export therefore
changes no behaviour.
"""

from __future__ import annotations

from rugmunch_scanner.detectors.pumpfun_enhanced import (
    BATCH_WINDOW_S,
    DEXSCREENER_URL,
    EARLY_SELL_THRESHOLD_S,
    HELIUS_API_URL,
    JUPITER_PRICE_URL,
    MIN_SIGNIFICANT_PROFIT_USD,
    PnLAnalysis,
    WalletTrade,
    _fetch_helius_transactions,
    analyze_wallet_pnl,
    check_pumpfun_enhanced,
    logger,
)

__all__ = [
    "BATCH_WINDOW_S",
    "DEXSCREENER_URL",
    "EARLY_SELL_THRESHOLD_S",
    "HELIUS_API_URL",
    "JUPITER_PRICE_URL",
    "MIN_SIGNIFICANT_PROFIT_USD",
    "PnLAnalysis",
    "WalletTrade",
    "_fetch_helius_transactions",
    "analyze_wallet_pnl",
    "check_pumpfun_enhanced",
    "logger",
]
