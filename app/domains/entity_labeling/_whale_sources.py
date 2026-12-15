"""Candidate mappers for whale, insider and watched-entity label promotion."""

from __future__ import annotations

from typing import Any

from ._whales_common import _int, _new_candidate, _num, _safe_address

WATCHED_TYPES = ("recurring_operator", "wallet")


def _pm_metrics(row: Any) -> dict[str, Any]:
    _address, fills, total, max_fill, markets, buy, high_price, late = row
    total_f, max_f, buy_f = _num(total), _num(max_fill), _num(buy)
    high_f, late_f = _num(high_price), _num(late)
    return {
        "fills": _int(fills),
        "markets": _int(markets),
        "total": total_f,
        "max_fill": max_f,
        "buy_share": buy_f / total_f if total_f else 0.0,
        "high_share": high_f / late_f if late_f else 0.0,
        "late": late_f,
        "late_share": late_f / total_f if total_f else 0.0,
    }


def _pm_whale_candidate(address: str, m: dict[str, Any]) -> dict[str, Any]:
    confidence = (
        0.80
        + 0.05 * (m["total"] >= 100_000)
        + 0.04 * (m["max_fill"] >= 50_000)
        + 0.02 * (m["markets"] >= 5)
        + 0.02 * (m["buy_share"] >= 0.8)
    )
    return _new_candidate(
        {
            "address": address,
            "chain": "polygon",
            "label_type": "prediction_whale",
            "name": f"Polymarket whale (${m['total']:,.0f} notional)",
            "source": "derived:polymarket_whales",
            "provenance": f"pm_trades fills={m['fills']} notional={m['total']:.2f} "
            f"max_fill={m['max_fill']:.2f} markets={m['markets']} "
            f"buy_share={m['buy_share']:.3f} late_notional={m['late']:.2f}",
            "confidence": confidence,
            "signals": [
                "source:pm_trades",
                f"notional:{m['total']:.2f}",
                f"max_fill:{m['max_fill']:.2f}",
                f"markets:{m['markets']}",
                f"fills:{m['fills']}",
            ],
            "tier": "E2",
        }
    )


def _pm_insider_candidate(address: str, m: dict[str, Any]) -> dict[str, Any]:
    confidence = (
        0.85
        + 0.03 * (m["late"] >= 100_000)
        + 0.03 * (m["markets"] >= 10)
        + 0.02 * (m["high_share"] >= 0.95)
    )
    return _new_candidate(
        {
            "address": address,
            "chain": "polygon",
            "label_type": "insider_candidate",
            "name": f"Polymarket insider candidate (${m['late']:,.0f} late notional)",
            "source": "derived:polymarket_insiders",
            "provenance": f"pm_trades late_notional={m['late']:.2f} late_share={m['late_share']:.3f} "
            f"high_price_share={m['high_share']:.3f} buy_share={m['buy_share']:.3f} "
            f"markets={m['markets']} fills={m['fills']}",
            "confidence": confidence,
            "signals": [
                "source:pm_trades",
                "pattern:late_high_price_buy",
                f"late_notional:{m['late']:.2f}",
                f"late_share:{m['late_share']:.3f}",
                f"high_price_share:{m['high_share']:.3f}",
                f"markets:{m['markets']}",
            ],
            "tier": "E2",
        }
    )


def _is_insider_shape(m: dict[str, Any]) -> bool:
    return (
        m["late"] >= 10_000
        and m["late_share"] >= 0.8
        and m["high_share"] >= 0.8
        and m["buy_share"] >= 0.8
        and m["markets"] >= 2
    )


def _is_whale_shape(m: dict[str, Any]) -> bool:
    return m["total"] >= 50_000 or m["max_fill"] >= 25_000


def _pm_candidate(row: Any, aliases: dict[str, str]) -> dict[str, Any] | None:
    address = _safe_address(row[0], "polygon", aliases)
    if not address:
        return None
    metrics = _pm_metrics(row)
    if _is_insider_shape(metrics):
        return _pm_insider_candidate(address, metrics)
    if _is_whale_shape(metrics):
        return _pm_whale_candidate(address, metrics)
    return None


def _hl_bet_candidate(row: Any) -> dict[str, Any] | None:
    address, observations, max_position, account_value, coin, side, leverage = row
    position_f, account_f, lev_f = (
        _num(max_position),
        _num(account_value),
        _num(leverage),
    )
    if position_f < 1_000_000 and account_f < 1_000_000:
        return None
    confidence = (
        0.85
        + 0.05 * (position_f >= 100_000_000)
        + 0.03 * (account_f >= 100_000_000)
        + 0.02 * (lev_f >= 5)
    )
    return _new_candidate(
        {
            "address": str(address),
            "chain": "hyperliquid",
            "label_type": "hyperliquid_whale",
            "name": f"Hyperliquid whale (${position_f:,.0f} position)",
            "source": "derived:hyperliquid_whales",
            "provenance": f"hl_whale_bets observations={_int(observations)} max_position={position_f:.2f} "
            f"account_value={account_f:.2f} coin={coin} side={side} leverage={lev_f:.2f}",
            "confidence": confidence,
            "signals": [
                "source:hl_whale_bets",
                f"max_position:{position_f:.2f}",
                f"account_value:{account_f:.2f}",
                f"coin:{coin}",
                f"leverage:{lev_f:.2f}",
            ],
            "tier": "E2",
        }
    )


def _hl_trade_candidate(row: Any) -> dict[str, Any] | None:
    address, fills, total, max_fill = row
    total_f, max_f, fills_i = _num(total), _num(max_fill), _int(fills)
    if total_f < 1_000_000 and max_f < 250_000:
        return None
    confidence = (
        0.80
        + 0.05 * (total_f >= 5_000_000)
        + 0.04 * (max_f >= 250_000)
        + 0.02 * (fills_i >= 100)
    )
    return _new_candidate(
        {
            "address": str(address),
            "chain": "hyperliquid",
            "label_type": "hyperliquid_whale",
            "name": f"Hyperliquid whale (${total_f:,.0f} traded notional)",
            "source": "derived:hyperliquid_whales",
            "provenance": f"hl_trades fills={fills_i} total_notional={total_f:.2f} max_fill={max_f:.2f}",
            "confidence": confidence,
            "signals": [
                "source:hl_trades",
                f"total_notional:{total_f:.2f}",
                f"max_fill:{max_f:.2f}",
                f"fills:{fills_i}",
            ],
            "tier": "E2",
        }
    )


def _watched_label_type(entity_type: str) -> str:
    if entity_type == "recurring_operator":
        return "prediction_recurring_operator"
    return "watched_entity"


def _observation_candidate(
    row: Any, aliases: dict[str, str], min_confidence: float
) -> dict[str, Any] | None:
    (
        address,
        chain_id,
        entity_type,
        observations,
        observers,
        confidence,
        obs_list,
        evidence,
    ) = row
    addr = _safe_address(address, str(chain_id), aliases)
    conf_f, observers_i = _num(confidence), _int(observers)
    if not addr or entity_type not in WATCHED_TYPES or conf_f < min_confidence:
        return None
    list_s = sorted(str(v) for v in obs_list)[:5]
    confidence_out = min(0.95, conf_f + 0.02 * (observers_i >= 2))
    return _new_candidate(
        {
            "address": addr,
            "chain": str(chain_id),
            "label_type": _watched_label_type(str(entity_type)),
            "name": f"watched {entity_type} ({_int(observations)} observation(s))",
            "source": "derived:watched_entity",
            "provenance": f"entity_observations observers={','.join(list_s)} "
            f"observations={_int(observations)} evidence={evidence}",
            "confidence": confidence_out,
            "signals": [
                "source:entity_observations",
                f"observations:{_int(observations)}",
                *[f"observer:{o}" for o in list_s],
            ],
            "tier": "E3" if observers_i >= 2 else "E2",
            "confirmations": min(5, observers_i + 1),
        }
    )


def _entity_candidate(
    row: Any, aliases: dict[str, str], min_confidence: float
) -> dict[str, Any] | None:
    (
        address,
        chain_id,
        entity_type,
        confidence,
        evidence,
        deployments,
        distinct_tokens,
    ) = row
    addr = _safe_address(address, str(chain_id), aliases)
    conf_f = _num(confidence)
    if not addr or conf_f < min_confidence:
        return None
    return _new_candidate(
        {
            "address": addr,
            "chain": str(chain_id),
            "label_type": _watched_label_type(str(entity_type)),
            "name": f"candidate {entity_type} ({_int(deployments)} observations)",
            "source": "derived:entity_candidate",
            "provenance": f"entity_candidates deployments={_int(deployments)} "
            f"distinct_tokens={_int(distinct_tokens)} evidence={evidence}",
            "confidence": conf_f,
            "signals": [
                "source:entity_candidates",
                f"deployments:{_int(deployments)}",
                f"distinct_tokens:{_int(distinct_tokens)}",
            ],
            "tier": "E2",
        }
    )


def _wallet_entity_candidate(
    row: Any, aliases: dict[str, str], min_confidence: float
) -> dict[str, Any] | None:
    address, chain_id, heuristic_type, confidence, entity_label = row
    addr = _safe_address(address, str(chain_id), aliases)
    conf_f = _num(confidence)
    if not addr or conf_f < min_confidence:
        return None
    return _new_candidate(
        {
            "address": addr,
            "chain": str(chain_id),
            "label_type": str(heuristic_type),
            "name": str(entity_label),
            "source": "derived:wallet_entities",
            "provenance": f"wallet_entities heuristic={heuristic_type} confidence={conf_f:.2f} "
            f"label={entity_label}",
            "confidence": conf_f,
            "signals": [
                "source:wallet_entities",
                f"heuristic:{heuristic_type}",
                f"entity_label:{entity_label}",
            ],
            "tier": "E2",
        }
    )
