"""Source queries and candidate mappers for whale/insider/watched labeling."""

from __future__ import annotations

from typing import Any

from ._ch import _rows


def _pm_query(limit: int) -> str:
    return (
        "SELECT lower(t.proxy_wallet) AS address, count() AS fills, "
        "round(sum(t.notional), 2) AS total_notional, "
        "round(max(t.notional), 2) AS max_fill, "
        "uniqExact(t.condition_id) AS markets, "
        "round(sumIf(t.notional, t.side = 'BUY'), 2) AS buy_notional, "
        "round(sumIf(t.notional, t.price >= 0.9), 2) AS high_price_notional, "
        "round(sumIf(t.notional, m.end_date IS NOT NULL AND t.ts BETWEEN "
        "m.end_date - INTERVAL 24 HOUR AND m.end_date), 2) AS late_notional "
        "FROM wallet_memory.pm_trades AS t LEFT JOIN wallet_memory.pm_markets AS m "
        "ON m.condition_id = t.condition_id "
        "WHERE t.proxy_wallet LIKE '0x%' "
        "GROUP BY address HAVING total_notional >= 50000 OR max_fill >= 25000 "
        f"OR late_notional >= 10000 ORDER BY total_notional DESC LIMIT {int(limit)}"
    )


def _hl_bets_query(limit: int) -> str:
    return (
        "SELECT lower(account) AS address, count() AS observations, "
        "round(max(position_value), 2) AS max_position, "
        "round(max(account_value), 2) AS max_account_value, any(coin) AS coin, "
        "any(side) AS side, round(max(leverage), 2) AS leverage "
        "FROM wallet_memory.hl_whale_bets WHERE account != '' GROUP BY address "
        "HAVING max_position >= 1000000 OR max_account_value >= 1000000 "
        f"ORDER BY max_position DESC LIMIT {int(limit)}"
    )


def _hl_trades_query(limit: int) -> str:
    return (
        "SELECT address, count() AS fills, round(sum(notional), 2) AS total_notional, "
        "round(max(notional), 2) AS max_fill FROM ("
        "SELECT lower(buyer) AS address, notional FROM wallet_memory.hl_trades WHERE buyer != '' "
        "UNION ALL SELECT lower(seller) AS address, notional FROM wallet_memory.hl_trades WHERE seller != ''"
        ") GROUP BY address HAVING total_notional >= 1000000 OR max_fill >= 250000 "
        f"ORDER BY total_notional DESC LIMIT {int(limit)}"
    )


def _watched_query(limit: int, min_confidence: float) -> str:
    return (
        "SELECT lower(address) AS address, chain_id, entity_type, "
        "count() AS observations, uniqExact(observer) AS observers, "
        "max(confidence) AS conf, groupUniqArray(observer) AS observer_list, "
        "any(evidence) AS evidence FROM wallet_memory.entity_observations "
        "WHERE observer NOT IN ('probe', 'rugbrain:scam_ingest') "
        "GROUP BY address, chain_id, entity_type "
        f"HAVING conf >= {float(min_confidence)} "
        "ORDER BY conf DESC LIMIT {limit}"
    ).format(limit=int(limit))


def _cancelled_query(limit: int) -> str:
    return (
        "SELECT lower(address) AS address, chain_id, entity_type, confidence, "
        "evidence, deployments, distinct_tokens FROM wallet_memory.entity_candidates "
        "WHERE state = 'candidate' AND entity_type IN ('recurring_operator', 'wallet') "
        f"ORDER BY confidence DESC LIMIT {int(limit)}"
    )


def _wallet_entities_query(limit: int, min_confidence: float) -> str:
    return (
        "SELECT lower(wallet_address) AS address, chain_id, heuristic_type, "
        "confidence_score, entity_label FROM wallet_memory.wallet_entities "
        "WHERE entity_category = 'prediction' AND wallet_address LIKE '0x%' "
        f"AND confidence_score >= {float(min_confidence)} "
        "AND heuristic_type IN ('insider_candidate', 'prediction_whale') "
        "ORDER BY confidence_score DESC LIMIT {limit}"
    ).format(limit=int(limit))


def _collect_rows(ch: Any, min_confidence: float, limit: int) -> dict[str, list[Any]]:
    return {
        "pm": _rows(ch, _pm_query(limit)),
        "hl_bets": _rows(ch, _hl_bets_query(limit)),
        "hl_trades": _rows(ch, _hl_trades_query(limit)),
        "watched": _rows(ch, _watched_query(limit, min_confidence)),
        "candidates": _rows(ch, _cancelled_query(limit)),
        "wallet_entities": _rows(ch, _wallet_entities_query(limit, min_confidence)),
    }
