"""Unified Scanner Router v3 - matches WalletScanner v3 fields.
``UnifiedTokenScanner`` and ``UnifiedWalletScanner`` are injected via
``Depends()`` so they can be mocked in tests.
"""

from __future__ import annotations

import re
from dataclasses import asdict, is_dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, model_validator

from app.config import settings
from app.core.errors import AppError
from app.core.internal_key import INTERNAL_API_KEY
from app.core.logging import get_logger
from app.domains.referral.links import affiliate_links
from app.domains.scanner.read_side import fetch_read_side
from app.features import get_token_scanner, get_wallet_scanner

if TYPE_CHECKING:
    from app.domains.scanner.unified import UnifiedTokenScanner
    from app.domains.wallet.unified_wallet_scanner import UnifiedWalletScanner

logger = get_logger(__name__)
router = APIRouter(prefix="/api/v2/scanner", tags=["scanner-v2"])
# Prefix-less router for the bot-facing /api/v1/scanner backtest endpoints
# (mounted via mount.py EXTRA_ROUTERS support — see below).
backtest_router = APIRouter(tags=["scanner-backtest"])
EXTRA_ROUTERS: list[APIRouter] = [backtest_router]


class TokenScanRequest(BaseModel):
    address: str
    chain: str = "solana"

    @model_validator(mode="after")
    def validate_address(self) -> TokenScanRequest:
        if self.chain == "solana":
            if not re.match(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$", self.address):
                raise ValueError("Invalid Solana address (expected 32-44 base58 chars)")
        else:
            if not re.match(r"^0x[0-9a-fA-F]{40}$", self.address):
                raise ValueError("Invalid EVM address (expected 0x + 40 hex chars)")
        return self


class WalletScanRequest(BaseModel):
    address: str
    chain: str = (
        ""  # empty = auto-detect from address format (0x → ethereum, base58 → solana)
    )


def _get_tier(request: Request) -> str:
    # SECURITY (TOP-100 #8, 2026-08-23): the client-supplied
    # ``X-Payment-Verified`` header is no longer honored — anyone could set it
    # and unlock pro-tier scans / bypass the wallet-data paywall. Paid tiers
    # must be established server-side (x402 payment settlement or an internal
    # key), never from headers an anonymous client controls.
    import hmac as _hmac

    supplied_key = request.headers.get("X-RMI-Key", "")
    if supplied_key and _hmac.compare_digest(supplied_key, INTERNAL_API_KEY):
        return "admin"
    return "free"


def _get_admin_key(request: Request) -> Any | None:
    return request.headers.get("X-Admin-Key") or request.headers.get("X-RMI-Key")


def _detect_chain(address: str) -> str:
    """Detect the blockchain from the address format.

    0x prefix = EVM address → ethereum. Anything else (base58) → solana.
    """
    addr = (address or "").strip()
    if addr.startswith(("0x", "0X")):
        return "ethereum"
    return "solana"


async def _verify_admin_dep(request: Request) -> bool:
    """Admin gate for backtest endpoints.

    Lazy import: ``app.routers.admin`` mounts its sub-routers at import
    time, so importing it here at module load would pull the whole admin
    panel into every scanner-router import.
    """
    from app.routers.admin import verify_admin

    return await verify_admin(request)


def _load_backtest_components() -> tuple[Any, Any, Any]:
    """Import the rugmunch-scanner backtest framework (lazy, optional).

    Returns ``(ScannerBacktester, KNOWN_RUGS, KNOWN_CLEAN)`` or raises
    ``AppError(503)`` when the scanner package is not installed.
    """
    try:
        from rugmunch_scanner.backtest.dataset import KNOWN_CLEAN, KNOWN_RUGS
        from rugmunch_scanner.backtest.framework import ScannerBacktester
    except ImportError as e:
        raise AppError(
            "Backtesting framework not available (rugmunch_scanner not installed)",
            status_code=503,
        ) from e
    return ScannerBacktester, KNOWN_RUGS, KNOWN_CLEAN


def _rates(matrix: dict[str, int]) -> dict[str, float | None]:
    """False-positive / false-negative rates from a confusion matrix."""
    fp = matrix["false_positives"]
    fn = matrix["false_negatives"]
    tn = matrix["true_negatives"]
    tp = matrix["true_positives"]
    fpr = fp / (fp + tn) if (fp + tn) > 0 else None
    fnr = fn / (fn + tp) if (fn + tp) > 0 else None
    return {"false_positive_rate": fpr, "false_negative_rate": fnr}


def _serialize_rag_context(rag_ctx: Any) -> dict[str, Any] | None:
    """Best-effort serialize RAGContext for the API response.

    Mirrors the compact shape the legacy scanner stores (see
    ``app/domains/scanner/service/scan.py``). Never raises — RAG
    enrichment is best-effort, so a broken RAG payload must not fail
    the scan response.
    """
    if rag_ctx is None:
        return None
    try:
        return {
            "similar_scams": [
                {
                    "content": h.content[:200],
                    "score": round(h.final_score or h.score, 4),
                    "collection": h.collection,
                    "doc_id": h.doc_id,
                }
                for h in rag_ctx.similar_scams[:5]
            ],
            "wallet_context": [
                {
                    "content": h.content[:200],
                    "score": round(h.final_score or h.score, 4),
                    "collection": h.collection,
                }
                for h in rag_ctx.wallet_context[:3]
            ],
            "market_signals": len(rag_ctx.market_context),
            "fusion_summary": rag_ctx.fusion_summary,
            "collections_searched": rag_ctx.collections_searched,
            "took_ms": rag_ctx.took_ms,
            "query_id": rag_ctx.query_id,
        }
    except Exception:
        return None


async def _attach_rug_prediction(
    payload: dict[str, Any], scan_mode: str
) -> dict[str, Any]:
    """Attach the AI rug prediction (``rug_pull_predictor`` tool) — fail-open.

    Only runs in advanced/deepscan mode where all 7 signal families
    (deployer, holders, liquidity, volume, bundles, tokenomics,
    microstructure) have data. A fusion failure never breaks the scan.
    """
    if scan_mode != "advanced":
        return payload
    try:
        from app.ai.rug_predictor import predict_rug_probability

        prediction = await predict_rug_probability(
            payload, str(payload.get("chain", "")), str(payload.get("token", ""))
        )
        payload["ai_rug_prediction"] = prediction
    except Exception as exc:
        logger.debug("AI rug prediction failed (fail-open): %s", exc)
        payload["ai_rug_prediction"] = None
    return payload


async def _attach_ai_verdict(payload: dict[str, Any]) -> dict[str, Any]:
    """Attach the AI narrative verdict (fail-open) — async context required."""
    try:
        from app.services.scan_verdict_ai import synthesize_scan_verdict

        verdict = await synthesize_scan_verdict(payload)
        if verdict:
            payload["ai_verdict"] = verdict
    except Exception:
        payload["ai_verdict"] = None
    return payload


# Premium/SENTINEL module names that only run in advanced (deepscan) mode.
# Used to compute ``modules_skipped`` for basic-mode scans.
ADVANCED_ONLY_MODULES: list[str] = [
    "bundle_analysis",
    "first_buyers",
    "wallet_metrics",
    "funding_analysis",
    "wallet_freshness",
    "holder_overlap",
    "holder_concentration",
    "dev_reputation",
    "metadata_fingerprint",
    "contract_authority",
    "proxy_detection",
    "lp_verification",
    "risk_report",
    "news_sentiment",
    "news_card",
    "event_correlation",
]


@router.post(
    "/token/scan",
    summary="Scan Token",
    description=(
        "Token scan with explicit mode selection. "
        "``scan_mode=basic`` (default): fast modules only (metadata, price, "
        "liquidity, basic security) — returns in ~3s. "
        "``scan_mode=advanced``: ALL modules including premium/SENTINEL "
        "(same as /token/deepscan)."
    ),
)
async def scan_token(
    request: Request,
    body: TokenScanRequest,
    scanner: UnifiedTokenScanner = Depends(get_token_scanner),
    scan_mode: str = Query("basic", pattern="^(basic|advanced)$"),
) -> dict[str, Any]:
    tier = _get_tier(request)
    return await _run_scan(scanner, body, tier, request, scan_mode)


@router.post(
    "/token/deepscan",
    summary="Deep Scan Token",
    description=(
        "Full deep scan — alias for ``scan_mode=advanced`` on /token/scan. "
        "Runs ALL modules including premium/SENTINEL (bundle detect, cluster "
        "map, dev finder, wash trade, MEV, sniper, insider, bot farm, holder "
        "analysis, LP verification, contract authority, proxy detection). "
        "Not gated — free to use. Kept for backward compatibility."
    ),
)
async def deepscan_token(
    request: Request,
    body: TokenScanRequest,
    scanner: UnifiedTokenScanner = Depends(get_token_scanner),
) -> dict[str, Any]:
    """Deep scan: forces elite tier to unlock all premium + SENTINEL modules.

    The regular /token/scan runs CORE + DEEP + INTEL phases (~20 modules).
    Deepscan turns on PREMIUM chains (bundle, cluster, dev-finder, sniper,
    bot-farm, copy-trade, insider, wash-trade, MEV, fresh-wallets) and
    SENTINEL free modules (holder analysis, LP verification, dev reputation,
    metadata fingerprint, contract authority, proxy detection).
    """
    admin_key = _get_admin_key(request)
    try:
        result = await scanner.scan(
            address=body.address,
            chain=body.chain,
            tier="elite",
            admin_key=admin_key,
            scan_mode="advanced",
        )
        payload = _format_scan_response(result, scan_mode="advanced")
        payload.update(await _enrich_token_metadata(body.chain, body.address))
        return await _attach_rug_prediction(
            await _attach_ai_verdict(payload), "advanced"
        )
    except Exception as e:
        raise AppError(f"Deep scan failed: {str(e)[:200]}", status_code=500) from e


async def _run_scan(
    scanner: UnifiedTokenScanner,
    body: TokenScanRequest,
    tier: str,
    request: Request,
    scan_mode: str = "basic",
) -> dict[str, Any]:
    """Run a token scan and format the response.

    ``scan_mode="basic"`` runs only the fast core modules (metadata, price,
    liquidity, basic security) — background deep/premium/SENTINEL phases are
    skipped. ``scan_mode="advanced"`` forces elite tier so every module runs
    (identical to /token/deepscan).
    """
    admin_key = _get_admin_key(request)
    effective_tier = "elite" if scan_mode == "advanced" else tier
    try:
        result = await scanner.scan(
            address=body.address,
            chain=body.chain,
            tier=effective_tier,
            admin_key=admin_key,
            scan_mode=scan_mode,
        )
        payload = _format_scan_response(result, scan_mode=scan_mode)
        if settings.scanner_service_url:
            read_side_data = await fetch_read_side(body.address, body.chain)
            if read_side_data is not None:
                payload["read_side_scan"] = read_side_data
        # DexScreener enrichment (icons/socials/dev info) — best-effort merge.
        payload.update(await _enrich_token_metadata(body.chain, body.address))
        return await _attach_rug_prediction(
            await _attach_ai_verdict(payload), scan_mode
        )
    except Exception as e:
        raise AppError(f"Scan failed: {str(e)[:200]}", status_code=500) from e


def _top_level_deployer(result: Any) -> dict[str, Any] | None:
    """Best-effort top-level deployer address for thin clients (bot + site).

    2026-08-25 quality push — "we always know the deployer": every scan
    response carries ONE canonical ``deployer_address`` field so consumers
    never dig through sentinel blobs / evidence nesting. Checked in order:
    dev_reputation evidence → SENTINEL free dev_reputation → SENTINEL
    metadata_fingerprint creator → deep_profile.deployer_profile.
    """
    candidates: list[tuple[str, Any]] = []
    dev = getattr(result, "dev_reputation", None)
    if isinstance(dev, dict):
        candidates.append(
            ("dev_reputation", dev.get("deployer_address") or dev.get("address"))
        )
    sent = getattr(result, "sentinel", None)
    if isinstance(sent, dict):
        free = sent.get("free") if isinstance(sent.get("free"), dict) else {}
        dr = free.get("dev_reputation")
        if isinstance(dr, dict):
            candidates.append(
                ("dev_reputation", dr.get("deployer_address") or dr.get("address"))
            )
        mf = free.get("metadata_fingerprint")
        if isinstance(mf, dict):
            candidates.append(("metadata_fingerprint", mf.get("creator")))
    dp = getattr(result, "deep_profile", None)
    dpp = getattr(dp, "deployer_profile", None) if dp is not None else None
    if dpp is not None:
        addr = (
            getattr(dpp, "address", None)
            if not isinstance(dpp, dict)
            else dpp.get("address")
        )
        candidates.append(("deployer_profile", addr))
    _empty = ("", "unknown", "null", "none", "0x", "0x0")
    for source, addr in candidates:
        if (
            isinstance(addr, str)
            and len(addr) >= 32
            and addr.strip().lower() not in _empty
        ):
            return {"address": addr.strip(), "source": source}
    return None


def _deep_links(token: str, chain: str) -> dict[str, str]:
    """Chain-aware explorer / chart / trading deep links for a token.

    Every link embeds the token address so thin clients (bot + site) can
    render one-tap deep links like the competitor bots do. Solana gets
    Solscan; EVM chains get Etherscan; chart/aggregator links are
    chain-aware for both.
    """
    c = (chain or "").strip().lower()
    t = (token or "").strip()
    links: dict[str, str] = {}
    if not t:
        return links
    if c in ("solana", "sol"):
        links["solscan"] = f"https://solscan.io/token/{t}"
    else:
        links["etherscan"] = f"https://etherscan.io/token/{t}"
    links["dexscreener"] = f"https://dexscreener.com/{c}/{t}"
    links["gmgn"] = f"https://gmgn.ai/{c}/token/{t}"
    if c not in ("solana", "sol"):
        links["defined"] = f"https://defined.fi/{c}/{t}"
    links["geckoterminal"] = f"https://www.geckoterminal.com/{c}/tokens/{t}"
    return links


def _calculate_dev_sold_pct(pair: dict[str, Any]) -> float | None:
    """Best-effort dev-sold percentage from a DexScreener pair payload.

    DexScreener exposes dev holdings (when present) as a percentage of
    supply still held by the dev wallet; sold % is the complement. Returns
    None when the field is absent or out of a sane range.
    """
    info = pair.get("info") if isinstance(pair, dict) else None
    dev = info.get("devHoldings") if isinstance(info, dict) else None
    if isinstance(dev, (int, float)) and 0 <= dev <= 100:
        return round(100 - dev, 2)
    return None


async def _enrich_token_metadata(chain: str, address: str) -> dict[str, Any]:
    """Fetch token icon, social links, and dev info from DexScreener.

    Merged into the scan response as a flat ``token_metadata`` block so thin
    clients (bot + site) can render icons/socials without extra calls.
    Best-effort: any failure returns {} and the scan response is unchanged.
    """
    import httpx

    try:
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.get(
                f"https://api.dexscreener.com/latest/dex/tokens/{address}"
            )
            if resp.status_code == 200:
                data = resp.json()
                pairs = data.get("pairs") or []
                if pairs:
                    p = pairs[0]
                    info = p.get("info") or {}
                    socials = info.get("socials") or []
                    websites = info.get("websites") or []
                    social_by_type = {
                        s.get("type", "").lower(): s.get("url", "")
                        for s in socials
                        if isinstance(s, dict)
                    }
                    return {
                        "token_icon": info.get("imageUrl", ""),
                        "social_links": {
                            "twitter": social_by_type.get("twitter", ""),
                            "telegram": social_by_type.get("telegram", ""),
                            "website": (websites[0].get("url", "") if websites else ""),
                        },
                        "dev_sold_pct": _calculate_dev_sold_pct(p),
                        "dev_holdings_pct": info.get("devHoldings", 0),
                        "dex_screener_url": p.get("url", ""),
                    }
    except Exception as exc:  # enrichment must never break a scan
        logger.debug("DexScreener token metadata enrichment failed: %s", exc)
    return {}


def _format_scan_response(result: Any, scan_mode: str = "basic") -> dict[str, Any]:
    """Format a ScanResult into the API response dict.

    ``scan_mode`` is echoed back so the frontend knows which mode ran.
    ``modules_run`` lists executed modules; ``modules_skipped`` lists the
    premium/SENTINEL modules that did not run (non-empty in basic mode).
    """
    # Track which sources were own data vs external API fallback
    own_data_modules = sum(
        1 for s in result.enrichment_sources if "own" in s.split(":")[-1].lower()
    )
    fallback_modules = sum(
        1
        for s in result.enrichment_sources
        if "own" not in s.split(":")[-1].lower()
        and s.split(":")[-1] not in ("", "unknown")
    )
    total_with_source = len(result.enrichment_sources)
    fallback_used = total_with_source > 0 and fallback_modules >= own_data_modules
    deployer_top = _top_level_deployer(result)
    ran = set(result.modules_run or [])
    modules_skipped = (
        [m for m in ADVANCED_ONLY_MODULES if m not in ran]
        if scan_mode == "basic"
        else []
    )
    # ── Rich-output surfacing (2026-08-25 quality push — beat Phanes):
    # convenience top-level fields extracted from the engine payloads the
    # scan already computed. Everything here is own-data — nothing is
    # fabricated; missing values stay None/absent. ──
    wm = result.wallet_metrics if isinstance(result.wallet_metrics, dict) else {}
    ba = result.bundle_analysis if isinstance(result.bundle_analysis, dict) else {}
    fb = result.first_buyers if isinstance(result.first_buyers, dict) else {}
    sent = result.sentinel if isinstance(result.sentinel, dict) else {}
    sent_free = sent.get("free") if isinstance(sent.get("free"), dict) else {}
    contract_authority = sent_free.get("contract_authority")
    hc = (
        result.holder_concentration
        if isinstance(result.holder_concentration, dict)
        else None
    )

    # Bundler / bundled-buyer counts (own bundle + first-buyers engines).
    bundle_wallets = ba.get("bundle_wallets")
    bundler_count = None
    if isinstance(bundle_wallets, list):
        bundler_count = len(bundle_wallets)
    elif isinstance(bundle_wallets, (int, float)):
        bundler_count = int(bundle_wallets)
    elif ba.get("funded_count") is not None:
        bundler_count = ba.get("funded_count")
    # Bundle graph (multi-signal): wallets, edges, clusters + the two shares.
    graph = ba.get("bundle_graph") if isinstance(ba.get("bundle_graph"), dict) else None
    bundle_pct_of_supply = (graph or {}).get("bundle_pct_of_supply")
    bundle_pct_of_fmv = (graph or {}).get("bundle_pct_of_first_minute_volume")
    bundle_conf = (graph or {}).get("confidence")
    bundle_tier = (graph or {}).get("confidence_tier")
    if bundler_count is None and isinstance(graph, dict) and graph.get("clusters"):
        bundler_count = int(graph["clusters"][0].get("size") or 0) or None
    buyers_list = fb.get("buyers") if isinstance(fb.get("buyers"), list) else []
    bundled_buyers = sum(
        1 for b in buyers_list if isinstance(b, dict) and b.get("bundled")
    )
    buyers_analyzed = fb.get("total_buyers") or len(buyers_list) or None
    bundler_pct = (
        round(bundled_buyers / buyers_analyzed * 100, 1)
        if buyers_analyzed and bundled_buyers
        else None
    )

    # Holder count / supply — best-effort from engine payloads.
    holder_count = (hc or {}).get("total_holders")
    if not holder_count and isinstance(ba.get("holder_count"), int):
        holder_count = ba["holder_count"]

    payload: dict[str, Any] = {
        "status": "ok",
        "token": result.token_address,
        "chain": result.chain,
        "name": result.name,
        "symbol": result.symbol,
        "price_usd": result.price_usd,
        "market_cap_usd": result.market_cap_usd,
        "liquidity_usd": result.liquidity_usd,
        "volume_24h_usd": result.volume_24h_usd,
        "age_hours": result.age_hours,
        "safety_score": result.safety_score,
        "confidence": result.confidence,
        "risk_level": result.risk_level,
        "risk_flags": result.risk_flags,
        "green_flags": result.green_flags,
        "breakdown": result.breakdown,
        "evidence": result.evidence,
        "modules_run": result.modules_run,
        "modules_skipped": modules_skipped,
        "scan_mode": scan_mode,
        # Structured error visibility (2026-09-02 hardening): WHY own-data
        # modules are missing — each entry {module, chain, error}.
        "errors": result.errors,
        "scan_duration_ms": result.scan_duration_ms,
        "tier": result.tier,
        "scanned_at": result.scanned_at,
        "background_status": result.background_status,
        "cached": result.cached,
        "stability": result.stability,
        "data_source": "databus",
        "freshness": result.scanned_at,
        "fallback_used": fallback_used,
        # Canonical top-level deployer (2026-08-25 quality push) — one field
        # every surface can render without nested digging.
        "deployer_address": (deployer_top or {}).get("address"),
        "deployer_source": (deployer_top or {}).get("source"),
        "data_sources": {
            "own_data_modules": own_data_modules,
            "external_fallback_modules": fallback_modules,
            "total_modules": len(result.modules_run),
        },
        "rag_context": _serialize_rag_context(result.rag_context),
        "news_sentiment": result.news_sentiment,
        "news_card": result.news_card,
        "sentinel": result.sentinel,
        "wallet_metrics": result.wallet_metrics,
        "bundle_analysis": result.bundle_analysis,
        # Own-data wallet metrics (2026-09-02 wallet_analysis fix): the
        # engines compute these but the formatter never surfaced them —
        # API consumers always saw None even on successful scans.
        "funding_analysis": result.funding_analysis,
        "wallet_freshness": result.wallet_freshness,
        "holder_overlap": result.holder_overlap,
        "first_buyers": result.first_buyers,
        # Phanes-parity token metrics (2026-09-02): dev-sold status,
        # DEX-paid status, ATH/current/1h price, launch-sniper count.
        "dev_sold": result.dev_sold,
        "dex_paid": result.dex_paid,
        "price_metrics": result.price_metrics,
        "sniper_count": result.sniper_count,
        # v2 structured RiskReport (unified/risk_report.py — Phase 5b): the
        # ~30-factor explainable report + beyond-market wallet-cluster graph
        # (8-leg risk_cluster engine) serialized for thin clients (bot +
        # site). The bot renders this block directly and falls back to
        # synthesizing the same shape only when it is absent (older backend).
        "risk_report": result.risk_report,
        # ── Rich-output block (2026-08-25 quality push) ──
        "holder_concentration": hc,
        "top_holders": (hc or {}).get("top_holders"),
        "holder_count": holder_count,
        "contract_authority": contract_authority,
        "bundler_count": bundler_count,
        "bundle_graph": graph,
        "bundle_pct_of_supply": bundle_pct_of_supply,
        "bundle_pct_of_first_minute_volume": bundle_pct_of_fmv,
        "bundle_confidence": bundle_conf,
        "bundle_confidence_tier": bundle_tier,
        "bundled_first_buyers": bundled_buyers or None,
        "bundler_pct": bundler_pct,
        "wallet_metrics_summary": {
            "holders_analyzed": wm.get("holders_analyzed"),
            "fresh_wallet_pct": wm.get("fresh_wallet_pct"),
            "cex_funded_pct": wm.get("cex_funded_pct"),
            "first_tx_pct": wm.get("first_tx_pct"),
        }
        if wm
        else None,
        "deep_links": _deep_links(result.token_address, result.chain),
        "affiliate_links": affiliate_links(result.token_address, result.chain),
        "deployer_profile": (
            asdict(result.deep_profile.deployer_profile)
            if result.deep_profile
            and is_dataclass(result.deep_profile.deployer_profile)
            and not isinstance(result.deep_profile.deployer_profile, type)
            else (
                result.deep_profile.deployer_profile
                if result.deep_profile and result.deep_profile.deployer_profile
                else None
            )
        ),
    }
    # ai_verdict: wired at the ASYNC route layer (see scan_verdict_ai.py) —
    # this formatter is sync and cannot await.
    return payload


@router.get(
    "/token/scan/{chain}/{address}/status",
    summary="Token Scan Status",
    description=(
        "Get the status of an in-flight token scan (or a completed cached result). "
        "The scan endpoint returns within ~25s while deep/intel/SENTINEL/news "
        "phases continue in the background; poll this endpoint for progress and "
        "the final full result."
    ),
)
async def get_token_scan_status(chain: str, address: str) -> dict[str, Any]:
    """Get status/progress of an in-flight scan (or a completed cached result)."""
    from app.domains.scanner.unified.scanner import scan_status

    status = await scan_status(chain, address)
    if status is None:
        raise AppError(f"No scan status found for {chain}:{address}", status_code=404)
    return status


@router.post(
    "/wallet/scan",
    summary="Scan Wallet",
    description="Comprehensive wallet scan with entity clustering, risk scoring, behavioral analysis, and RAG-based threat intelligence matching.",
)
async def scan_wallet(
    request: Request,
    body: WalletScanRequest,
    scanner: UnifiedWalletScanner = Depends(get_wallet_scanner),
) -> dict[str, Any]:
    tier = _get_tier(request)
    admin_key = _get_admin_key(request)

    # P0-5: wallet data is tier-gated (PUBLIC_WEB denied in the access matrix).
    # Never return a false-success 200 with zero-filled wallet fields — tell the
    # caller to sign up instead.
    if tier == "free":
        return {
            "data_gated": "requires_auth",
            "message": "Sign up for free beta to unlock wallet data",
        }

    # Auto-detect chain from address format when not explicitly provided
    # (default was "solana", which misrouted 0x EVM addresses).
    chain = body.chain or _detect_chain(body.address)

    try:
        result = await scanner.scan(
            address=body.address, chain=chain, tier=tier, admin_key=admin_key
        )
        # Defense in depth: if a databus fetch still came back denied (e.g. bad
        # admin key), surface the gate instead of the zero-filled scan result.
        if result.data_gated:
            return {
                "data_gated": result.data_gated,
                "message": "Sign up for free beta to unlock wallet data",
            }
        return {
            "status": "ok",
            "address": result.address,
            "chain": result.chain,
            "labels": result.labels,
            "entity_name": result.entity_name,
            "entity_type": result.entity_type,
            "persona": result.persona,
            "persona_confidence": result.persona_confidence,
            "total_value_usd": result.total_value_usd,
            "token_count": result.token_count,
            "scam_tokens_held": result.scam_tokens_held,
            "scam_exposure_pct": result.scam_exposure_pct,
            "risk_score": result.risk_score,
            "risk_flags": result.risk_flags,
            "rag_matches": len(result.rag_matches),
            "behavior_patterns": result.behavior_patterns,
            "smart_money_overlap": result.smart_money_overlap,
            "risk_forecast": result.risk_forecast,
            "modules_run": result.modules_run,
            "scan_duration_ms": result.scan_duration_ms,
            "tier": result.tier,
            "scanned_at": result.scanned_at,
            "data_source": "databus",
            "freshness": result.scanned_at,
            "fallback_used": result.risk_score is None,
        }
    except Exception as e:
        raise AppError(f"Scan failed: {str(e)[:200]}", status_code=500) from e


# ── Scanner backtest (bot /backtest + /accuracy admin commands) ──────
# Lives on the prefix-less backtest_router: the bot calls /api/v1/scanner/*
# while this module's main router prefix is /api/v2/scanner.


@backtest_router.post(
    "/api/v1/scanner/backtest",
    summary="Run scanner backtest against known rug/clean tokens",
)
async def scanner_backtest(_=Depends(_verify_admin_dep)) -> dict[str, Any]:
    """Run backtest using known rug/clean token datasets."""
    backtester_cls, known_rugs, known_clean = _load_backtest_components()
    backtester = backtester_cls(known_rugs=known_rugs, known_clean=known_clean)
    try:
        results = await backtester.run_backtest()
    except Exception as e:
        raise AppError(f"Backtest failed: {str(e)[:200]}", status_code=500) from e
    matrix = {
        k: results[k]
        for k in (
            "true_positives",
            "false_positives",
            "false_negatives",
            "true_negatives",
        )
    }
    return {
        "metrics": {
            "precision": results.get("precision"),
            "recall": results.get("recall"),
            "f1": results.get("f1"),
        },
        "confusion_matrix": matrix,
        **_rates(matrix),
        "sample_size": len(results.get("per_token_results", [])),
        "per_token_results": results.get("per_token_results"),
        "last_run": datetime.now(UTC).isoformat(),
    }


@backtest_router.get(
    "/api/v1/scanner/accuracy", summary="Get scanner accuracy stats from last backtest"
)
async def scanner_accuracy(_=Depends(_verify_admin_dep)) -> dict[str, Any]:
    """Get precision/recall/F1 from the last backtest run."""
    backtester_cls, known_rugs, known_clean = _load_backtest_components()
    backtester = backtester_cls(known_rugs=known_rugs, known_clean=known_clean)
    try:
        results = await backtester.run_backtest()
    except Exception as e:
        raise AppError(f"Backtest failed: {str(e)[:200]}", status_code=500) from e
    matrix = {
        k: results[k]
        for k in (
            "true_positives",
            "false_positives",
            "false_negatives",
            "true_negatives",
        )
    }
    return {
        "metrics": {
            "precision": results.get("precision"),
            "recall": results.get("recall"),
            "f1": results.get("f1"),
            **_rates(matrix),
        },
        "confusion_matrix": matrix,
        "true_positives": results.get("true_positives"),
        "false_positives": results.get("false_positives"),
        "false_negatives": results.get("false_negatives"),
        "true_negatives": results.get("true_negatives"),
        "sample_size": len(results.get("per_token_results", [])),
        "last_run": datetime.now(UTC).isoformat(),
    }
