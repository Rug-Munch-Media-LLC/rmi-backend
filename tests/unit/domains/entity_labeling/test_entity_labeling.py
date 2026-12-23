"""Unit tests for entity-labeling audits and feedback promotion (no live DB)."""

from __future__ import annotations

from typing import Any

from app.domains.entity_labeling.actors import audit_actor_classes
from app.domains.entity_labeling.dedupe import audit_dedupe
from app.domains.entity_labeling.exclusion import audit_exclusion_integrity
from app.domains.entity_labeling.feedback import promote_scan_feedback
from app.domains.entity_labeling.metrics import label_quality_metrics
from app.domains.entity_labeling.sources import audit_source_coverage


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


def _check(checks: list[tuple[Any, Any]]) -> bool:
    for actual, expected in checks:
        assert actual == expected
    return True


def _has(q: str, *needles: str) -> bool:
    return all(n in q for n in needles)


def _rule(*needles: str, rows: list[Any]):
    return (lambda q: _has(q, *needles), rows)


def _quality_rules() -> list[tuple[Any, list[Any]]]:
    return [
        _rule(
            "uniqExact(address) FROM wallet_memory.entity_labels FINAL",
            rows=[(100,)],
        ),
        _rule(
            "label_type IN ('sanctioned', 'state_actor', 'sanctions')",
            rows=[(12,)],
        ),
        _rule(
            "SELECT count() FROM wallet_memory.entity_labels FINAL",
            rows=[(90,)],
        ),
        _rule("SELECT count() FROM wallet_memory.entity_labels", rows=[(120,)]),
        _rule("round(avg(confidence), 3)", rows=[(0.82,)]),
        _rule(
            "GROUP BY entity_type ORDER BY c DESC",
            rows=[("exchange", 50), ("malicious", 40)],
        ),
        _rule("GROUP BY evidence_tier", rows=[("E1", 60), ("E3", 30)]),
        _rule(
            "GROUP BY chain_id ORDER BY c DESC",
            rows=[("ethereum", 80)],
        ),
        _rule("HAVING c > 1", rows=[(7,)]),
        (lambda q: _has(q, "countIf(") and _has(q, "HAVING countIf"), [(2,)]),
        _rule("WHERE addresses = 0", rows=[("laser_pointer",)]),
        _rule(
            "uniqExact(address) FROM wallet_memory.entity_observations",
            rows=[(500,)],
        ),
        _rule(
            "uniqExact(address) FROM wallet_memory.rag_scan_labels",
            rows=[(300,)],
        ),
    ]


def test_label_quality_metrics_reports_dupes_and_conflicts() -> None:
    report = label_quality_metrics(_FakeCH(_quality_rules()))
    assert _check(
        [
            (report["raw_rows"], 120),
            (report["final_rows"], 90),
            (report["duplicate_rows_after_final"], 30),
            (report["avg_confidence"], 0.82),
            (report["duplicate_address_chain_groups"], 7),
            (report["infra_risk_conflict_groups"], 2),
            (report["zero_coverage_classes"], ["laser_pointer"]),
            (report["sanctioned_rows"], 12),
        ]
    )


def _exclusion_rules() -> list[tuple[Any, list[Any]]]:
    sample = (
        "0xabc",
        "ethereum",
        ["exchange", "sanctioned"],
        ["cex_hot_wallet", "dprk_state_actor"],
        ["Binance Dep", "LAZARUS GROUP"],
        ["eth_labels_accounts", "ofac_sdn"],
    )
    return [
        _rule("FROM wallet_memory.entity_labels FINAL WHERE", rows=[(4,)]),
        _rule("s INNER JOIN", rows=[(1,)]),
        _rule("hasAny(groupUniqArray(entity_type)", rows=[(6,)]),
        (
            lambda q: _has(q, "HAVING countIf(") and not _has(q, "ORDER BY chain_id"),
            [(9,)],
        ),
        _rule("ORDER BY chain_id", rows=[sample]),
    ]


def test_exclusion_audit_flags_infra_risk_conflicts() -> None:
    report = audit_exclusion_integrity(_FakeCH(_exclusion_rules()))
    assert _check(
        [
            (report["same_row_infra_risk_conflicts"], 4),
            (report["cross_class_infra_risk_groups"], 9),
            (report["cex_dex_risk_groups"], 6),
            (report["wallet_labels_sanctioned_infra_join"], 1),
            (
                report["samples"][0]["resolution"].startswith(
                    "sanctioned_infra_review"
                ),
                True,
            ),
        ]
    )


def _dedupe_rules() -> list[tuple[Any, list[Any]]]:
    sample = (
        "0xabc",
        "ethereum",
        ["malicious", "malicious"],
        ["a", "b"],
        ["s1", "s2"],
        2,
    )
    return [
        (
            lambda q: (
                all(
                    _has(q, needle)
                    for needle in ("HAVING c > 1", "sum(c - 1)", "groupArray")
                )
                and False
            ),
            [],
        ),
        (
            lambda q: (
                _has(q, "HAVING c > 1")
                and not _has(q, "sum(c - 1)")
                and not _has(q, "groupArray")
            ),
            [(25,)],
        ),
        _rule("sum(c - 1)", rows=[(40,)]),
        _rule("uniqExact(address) AS u", rows=[(22,)]),
        _rule("uniqExact(entity_type) > 1", rows=[(5,)]),
        _rule("raw_chains", rows=[(3,)]),
        _rule("groupArray(entity_type)", rows=[sample]),
    ]


def test_dedupe_audit_reports_alias_and_case_duplicates() -> None:
    report = audit_dedupe(_FakeCH(_dedupe_rules()))
    assert _check(
        [
            (report["duplicate_groups"], 25),
            (report["duplicate_row_excess"], 40),
            (report["case_only_duplicate_groups"], 22),
            (report["chain_alias_duplicate_groups"], 3),
            (report["samples"][0]["rows"], 2),
        ]
    )


def _actor_rules() -> list[tuple[Any, list[Any]]]:
    return [
        _rule(
            "FROM wallet_memory.chain_alias",
            rows=[("btc", "bitcoin"), ("eth", "ethereum")],
        ),
        _rule(
            "FROM wallet_memory.sanctions_crypto",
            rows=[
                ("TAddr1", "TRX", "CHEIL CREDIT BANK", "DPRK4"),
                ("0xABC", "ETH", "ISLAMIC REVOLUTIONARY GUARD", "IRGC"),
                ("TAddr2", "TRX", "Some Person", "SDGT"),
            ],
        ),
        _rule(
            "FROM wallet_memory.entity_labels FINAL WHERE",
            rows=[("TAddr1", "tron", "dprk_state_actor", "sanctioned")],
        ),
    ]


def test_actor_audit_classifies_programs_and_finds_missing_sanctions() -> None:
    report = audit_actor_classes(_FakeCH(_actor_rules()))
    assert _check(
        [
            (report["sanctions_crypto_rows"], 3),
            (report["classified_actor_counts"]["dprk_state_actor"], 1),
            (report["classified_actor_counts"]["iran_irgc"], 1),
            (report["missing_sanctioned_total"], 2),
            (report["missing_sanctioned_by_chain"]["tron"], 1),
        ]
    )


def _feedback_rules(obs_addr: str, infra_addr: str, rag_addr: str):
    return [
        _rule(
            "FROM wallet_memory.chain_alias",
            rows=[("btc", "bitcoin"), ("eth", "ethereum")],
        ),
        _rule(
            "FROM wallet_memory.entity_observations ",
            "GROUP BY",
            rows=[
                (obs_addr, "bitcoin", "malicious", 10, 2, 3, 0.85, ["scanner"]),
                (infra_addr, "ethereum", "malicious", 3, 1, 1, 0.8, ["scanner"]),
            ],
        ),
        _rule(
            "FROM wallet_memory.rag_scan_labels",
            rows=[(f"base_{rag_addr}", "base", 82, "Risky", "RSK", "rugbrain_scanner")],
        ),
        _rule(
            "FROM wallet_memory.entity_labels FINAL",
            " IN (",
            rows=[
                (
                    obs_addr,
                    "btc",
                    "malicious",
                    "malicious",
                    "scam",
                    "old",
                    "scam_addr",
                    0.9,
                ),
                (
                    infra_addr,
                    "ethereum",
                    "exchange",
                    "exchange",
                    "cex_hot_wallet",
                    "Binance",
                    "eth_labels",
                    1.0,
                ),
            ],
        ),
    ]


def test_feedback_promotion_dedupes_aliases_and_skips_infra() -> None:
    obs_addr = "0x" + "a" * 40
    infra_addr = "0x" + "b" * 40
    rag_addr = "0x" + "c" * 40
    ch = _FakeCH(_feedback_rules(obs_addr, infra_addr, rag_addr))
    preview = promote_scan_feedback(ch, apply=False)
    assert _check(
        [
            (preview["deduped_candidates"], 3),
            (preview["skipped_existing_risk"], 1),
            (preview["skipped_infra"], 1),
            (preview["would_insert"], 1),
            (preview["inserted"], 0),
            (preview["samples"][0]["address"], rag_addr),
            (preview["samples"][0]["label_type"], "scan_high_risk"),
        ]
    )
    applied = promote_scan_feedback(ch, apply=True)
    table, data, columns = ch.inserts[0]
    assert _check(
        [
            (applied["inserted"], 1),
            (table, "wallet_memory.entity_labels"),
            (data[0][0], rag_addr),
            (data[0][2], "malicious"),
            (columns is not None and "provenance" in columns, True),
        ]
    )


def _source_rules() -> list[tuple[Any, list[Any]]]:
    return [
        _rule("source = 'ofac_sdn'", rows=[(613,)]),
        _rule("FROM wallet_memory.sanctions_crypto", rows=[(500,)]),
        _rule("dprk_state_actor", "label_class IN", rows=[(208,)]),
        _rule("source = 'kol_wallets'", rows=[(196,)]),
        _rule("observer = 'rugbrain:x_intel'", rows=[(3,)]),
        _rule("observer LIKE 'scanner%'", rows=[(2,)]),
        _rule("observer LIKE '%scam_ingest%'", rows=[(208248,)]),
        _rule("FROM wallet_memory.rag_scan_labels", rows=[(52461,)]),
        _rule("lower(observer) LIKE '%dune%'", rows=[(0,)]),
    ]


def test_source_coverage_counts_expanded_sources() -> None:
    report = audit_source_coverage(_FakeCH(_source_rules()))
    assert _check(
        [
            (report["ofac_sdn_entity_labels"], 613),
            (report["actor_class_entity_labels"], 208),
            (report["x_intel_observations"], 3),
            (report["dune_rows"], 0),
            ("read-only" in report["dune_status"], True),
        ]
    )
