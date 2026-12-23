"""Unit tests for whale/insider/watched entity-label promotion (no live DB)."""

from __future__ import annotations

from typing import Any

from app.domains.entity_labeling.whales import promote_whale_labels


class _Result:
    def __init__(self, rows: list[Any]) -> None:
        self.result_rows = rows


class _FakeCH:
    def __init__(self, rules: list[tuple[Any, list[Any]]]) -> None:
        self.rules = rules
        self.queries: list[str] = []
        self.inserts: list[tuple[str, list[tuple[Any, ...]], list[str] | None]] = []

    def query(self, sql: str) -> _Result:
        self.queries.append(sql)
        for predicate, rows in self.rules:
            if predicate(sql):
                return _Result(rows)
        return _Result([])

    def execute(self, sql: str) -> list[Any]:
        self.queries.append(sql)
        return []

    def insert(
        self,
        table: str,
        data: list[tuple[Any, ...]],
        column_names: list[str] | None = None,
    ) -> None:
        self.inserts.append((table, data, column_names))


def _has(q: str, *needles: str) -> bool:
    return all(n in q for n in needles)


def _check(checks: list[tuple[Any, Any]]) -> bool:
    for actual, expected in checks:
        assert actual == expected
    return True


def _rule(needles: tuple[str, ...], rows: list[Any]) -> tuple[Any, list[Any]]:
    return (lambda q: _has(q, *needles), rows)


def _pm_row(addr: str) -> tuple[Any, ...]:
    return (addr, 2, 60000.0, 30000.0, 2, 60000.0, 0.0, 0.0)


def _pm_rule(rows: list[Any]) -> tuple[Any, list[Any]]:
    return _rule(("FROM wallet_memory.pm_trades",), rows)


def _hl_bets_rule(rows: list[Any]) -> tuple[Any, list[Any]]:
    return _rule(("FROM wallet_memory.hl_whale_bets",), rows)


def _hl_trades_rule(rows: list[Any]) -> tuple[Any, list[Any]]:
    return _rule(("FROM wallet_memory.hl_trades",), rows)


def _obs_rule(rows: list[Any]) -> tuple[Any, list[Any]]:
    return _rule(("FROM wallet_memory.entity_observations", "GROUP BY"), rows)


def _we_rule(rows: list[Any]) -> tuple[Any, list[Any]]:
    return _rule(("FROM wallet_memory.wallet_entities",), rows)


def _wallet_labels_rule(rows: list[Any]) -> tuple[Any, list[Any]]:
    return _rule(("FROM wallet_memory.wallet_labels", "polymarket_activity"), rows)


def _sanctions_rule(rows: list[Any]) -> tuple[Any, list[Any]]:
    return _rule(("FROM wallet_memory.sanctions_crypto",), rows)


def _existing_rule(rows: list[Any]) -> tuple[Any, list[Any]]:
    return _rule(("FROM wallet_memory.entity_labels FINAL", " IN ("), rows)


def test_pm_insider_beats_whale_and_corroborates_tier() -> None:
    addr = "0x" + "a" * 40
    row = (addr, 5, 120000.0, 90000.0, 4, 120000.0, 110000.0, 110000.0)
    ch = _FakeCH(
        [
            _pm_rule([row]),
            _wallet_labels_rule([(addr, "insider_candidate", 0.85)]),
        ]
    )
    report = promote_whale_labels(ch, apply=False)
    sample = report["samples"][0]
    assert _check(
        [
            (report["deduped_candidates"], 1),
            (sample["label_type"], "insider_candidate"),
            (sample["evidence_tier"], "E3"),
            (sample["confidence"] <= 0.95, True),
            (report["would_insert"], 1),
            (report["inserted"], 0),
            (ch.inserts, []),
        ]
    )


def test_hl_whale_bets_and_trades_dedupe_by_address() -> None:
    addr = "0x" + "b" * 40
    ch = _FakeCH(
        [
            _hl_bets_rule([(addr, 4, 200000000.0, 210000000.0, "ETH", "short", 5.0)]),
            _hl_trades_rule([(addr, 20, 5000000.0, 400000.0)]),
        ]
    )
    report = promote_whale_labels(ch, apply=False)
    sample = report["samples"][0]
    assert _check(
        [
            (report["deduped_candidates"], 1),
            (sample["chain_id"], "hyperliquid"),
            (sample["label_type"], "hyperliquid_whale"),
        ]
    )


def test_watched_entity_and_wallet_entity_sources_promote() -> None:
    obs_addr = "0x" + "c" * 40
    we_addr = "0x" + "d" * 40
    ch = _FakeCH(
        [
            _obs_rule(
                [
                    (
                        obs_addr,
                        "polygon",
                        "recurring_operator",
                        3,
                        2,
                        0.9,
                        ["growth:pm_recurrence"],
                        "late_markets=3",
                    )
                ]
            ),
            _we_rule(
                [
                    (
                        we_addr,
                        "polymarket",
                        "insider_candidate",
                        0.82,
                        "Polymarket insider candidate",
                    )
                ]
            ),
        ]
    )
    report = promote_whale_labels(ch, apply=False)
    by_addr = {s["address"]: s for s in report["samples"]}
    assert _check(
        [
            (report["deduped_candidates"], 2),
            (by_addr[obs_addr]["label_type"], "prediction_recurring_operator"),
            (by_addr[obs_addr]["evidence_tier"], "E3"),
            (by_addr[we_addr]["label_type"], "insider_candidate"),
        ]
    )


def test_sanctions_infra_risk_and_existing_are_skipped() -> None:
    sanctioned = "0x" + "1" * 40
    infra = "0x" + "2" * 40
    existing = "0x" + "3" * 40
    new = "0x" + "4" * 40
    rows = [_pm_row(a) for a in (sanctioned, infra, existing, new)]
    ch = _FakeCH(
        [
            _pm_rule(rows),
            _sanctions_rule([(sanctioned, "LAZARUS GROUP", "DPRK4")]),
            _existing_rule(
                [
                    (
                        infra,
                        "polygon",
                        "exchange",
                        "cex_hot_wallet",
                        "cex_hot_wallet",
                        "Binance",
                        "eth_labels",
                        1.0,
                    ),
                    (
                        existing,
                        "polygon",
                        "wallet",
                        "wallet",
                        "prediction_whale",
                        "x",
                        "derived:polymarket_whales",
                        0.9,
                    ),
                ]
            ),
        ]
    )
    report = promote_whale_labels(ch, apply=False)
    skipped = report["skipped"]
    assert _check(
        [
            (skipped["actor_overlap"], 1),
            (skipped["infra"], 1),
            (skipped["existing"], 1),
            (report["samples"][0]["address"], new),
            (report["actor_overlaps"][0]["actor"], "dprk_state_actor"),
        ]
    )


def test_apply_writes_columns_with_evidence_and_label_class() -> None:
    addr = "0x" + "e" * 40
    ch = _FakeCH(
        [_pm_rule([(addr, 3, 80000.0, 40000.0, 2, 80000.0, 0.0, 0.0)])],
    )
    report = promote_whale_labels(ch, apply=True)
    table, data, columns = ch.inserts[0]
    row = dict(zip(columns, data[0], strict=True))
    assert _check(
        [
            (report["inserted"], 1),
            (table, "wallet_memory.entity_labels"),
            (row["address"], addr),
            (row["label_class"], "wallet"),
            (row["evidence_tier"] in ("E2", "E3"), True),
            (bool(row["signals"]), True),
            (row["confidence"] <= 0.95, True),
        ]
    )
