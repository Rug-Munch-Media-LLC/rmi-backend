"""Tests for referral attribution: allowlist, rejection, hashing, endpoints."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.domains.referral.allowlist import (
    InvalidAttributionError,
    UnknownPartnerError,
    resolve_partner_url,
    validate_code,
    validate_surface,
)
from app.domains.referral.constants import VENUES
from app.domains.referral.deps import get_store, require_internal_key
from app.domains.referral.hashing import hash_identifier
from app.domains.referral.links import affiliate_links
from app.domains.referral.router import router


class FakeStore:
    """In-memory stand-in for ReferralStore."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        self.fail = False

    async def record(self, **row: Any) -> uuid.UUID:
        if self.fail:
            raise RuntimeError("db down")
        self.rows.append(row)
        return uuid.uuid4()

    async def stats(
        self, *, partner: str | None = None, days: int = 7, limit: int = 100
    ):
        return [{"partner": partner or "jupiter", "clicks": len(self.rows)}]


@pytest.fixture
def api() -> Iterator[tuple[TestClient, FakeStore]]:
    store = FakeStore()
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[require_internal_key] = lambda: None
    with TestClient(app) as client:
        yield client, store


# ── allowlist ────────────────────────────────────────────────────────────


def _expects_code(venue: dict[str, Any]) -> bool:
    return (
        venue.get("token_url") is None
        and bool(venue.get("code"))
        and venue["key"] != "jupiter"
    )


def _assert_partner_host(venue: dict[str, Any]) -> None:
    url = resolve_partner_url(str(venue["key"]), "rugmunch")
    expected_host = str(venue["entry_url"]).split("/")[2]
    assert url.startswith("https://")
    assert expected_host in url
    if _expects_code(venue):
        assert "rugmunch" in url


def test_every_allowlisted_partner_resolves_to_its_own_https_host() -> None:
    for venue in VENUES:
        url = resolve_partner_url(str(venue["key"]), "rugmunch")
        assert url.startswith("https://")
        _assert_partner_host(venue)


def test_padre_token_url_uses_full_chain_slug_and_rk() -> None:
    mint = "7xKXtg2CW87d97TXJSDpbD5jBkheTqA83TZRuJosgAsU"
    url = resolve_partner_url("padre", "crm", token=mint, chain="solana")
    assert url == f"https://trade.padre.gg/trade/solana/{mint}?rk=crm"
    evm = "0x9f8f72aa9304c8b593d555f12ef6589cc3a579a2"
    assert resolve_partner_url("padre", "crm", token=evm, chain="bsc").endswith(
        f"/trade/bsc/{evm}?rk=crm"
    )


def test_jupiter_never_carries_invented_ref_query() -> None:
    mint = "7xKXtg2CW87d97TXJSDpbD5jBkheTqA83TZRuJosgAsU"
    url = resolve_partner_url("jupiter", "rugmunch", token=mint, chain="solana")
    assert url == f"https://jup.ag/swap/SOL-{mint}"
    assert "ref=" not in url


def _assert_solana_ranks(rows: list[dict[str, Any]]) -> None:
    assert [r["venue"] for r in rows] == ["gmgn", "jupiter", "padre"]
    jupiter = rows[1]
    assert jupiter["referral_account"] == "8ouwE3sx6im8pDVwKRZ6n2QNjZwLmrBQ1XTiHhsXge39"


def test_affiliate_links_ranks_top_three_chain_aware() -> None:
    mint = "7xKXtg2CW87d97TXJSDpbD5jBkheTqA83TZRuJosgAsU"
    rows = affiliate_links(mint, "solana")
    assert [r["venue"] for r in rows] == ["gmgn", "jupiter", "padre"]
    assert rows[0]["url"] == f"https://gmgn.ai/sol/token/rugmunch_{mint}"
    assert rows[1]["url"] == f"https://jup.ag/swap/SOL-{mint}"
    assert rows[1]["referral_account"] == "8ouwE3sx6im8pDVwKRZ6n2QNjZwLmrBQ1XTiHhsXge39"


def test_affiliate_links_padre_token_route_is_ranked_third() -> None:
    mint = "7xKXtg2CW87d97TXJSDpbD5jBkheTqA83TZRuJosgAsU"
    rows = affiliate_links(mint, "solana")
    assert rows[2]["url"] == f"https://trade.padre.gg/trade/solana/{mint}?rk=crm"


def test_affiliate_links_bsc_ranks_chain_aware() -> None:
    evm = "0x9f8f72aa9304c8b593d555f12ef6589cc3a579a2"
    bsc = affiliate_links(evm, "bsc")
    assert [r["venue"] for r in bsc] == ["gmgn", "padre", "banana"]
    assert bsc[1]["url"].endswith(f"/trade/bsc/{evm}?rk=crm")
    assert all("ref=" not in r["url"] for r in affiliate_links(evm, "ethereum"))


def test_affiliate_links_hyperliquid_and_empty() -> None:
    evm = "0x9f8f72aa9304c8b593d555f12ef6589cc3a579a2"
    hyper = affiliate_links("", "hyperliquid")
    assert hyper[0]["url"] == "https://app.hyperliquid.xyz/join/rugmunch"
    assert affiliate_links(evm, "unknown-chain") == []
    assert affiliate_links(evm, "bsc", limit=0) == []


def test_unknown_partner_is_rejected() -> None:
    with pytest.raises(UnknownPartnerError):
        resolve_partner_url("not-a-partner", "code")


@pytest.mark.parametrize(
    "bad_code",
    ["https://evil.example", "//evil.example", "../etc/passwd", "a b", "code?x=1", ""],
)
def test_code_cannot_smuggle_a_url(bad_code: str) -> None:
    with pytest.raises(InvalidAttributionError):
        validate_code(bad_code)


def test_unknown_surface_is_rejected() -> None:
    with pytest.raises(InvalidAttributionError):
        validate_surface("carrier-pigeon")


# ── hashing ──────────────────────────────────────────────────────────────


def test_hash_is_stable_and_does_not_contain_the_raw_identifier() -> None:
    digest = hash_identifier("user-12345")
    assert digest == hash_identifier("user-12345")
    assert digest is not None
    assert "user-12345" not in digest
    assert len(digest) == 32


def test_hash_differs_per_identifier_and_skips_empty() -> None:
    assert hash_identifier("a") != hash_identifier("b")
    assert hash_identifier(None) is None
    assert hash_identifier("   ") is None


def test_hash_salt_changes_the_digest(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REFERRAL_HASH_SALT", "salt-one")
    first = hash_identifier("user-1")
    monkeypatch.setenv("REFERRAL_HASH_SALT", "salt-two")
    assert first != hash_identifier("user-1")


# ── endpoints ────────────────────────────────────────────────────────────


def test_click_records_hashed_identifiers(api: tuple[TestClient, FakeStore]) -> None:
    client, store = api
    resp = client.post(
        "/api/v1/referral/click",
        json={
            "partner": "jupiter",
            "code": "rugmunch",
            "surface": "bot",
            "tier": "pro",
            "user_id": "tg:98765",
            "chat_id": "-100200300",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["target_url"].startswith("https://jup.ag/")
    assert store.rows[0]["surface"] == "bot"
    assert store.rows[0]["tier"] == "pro"
    assert store.rows[0]["referrer_hash"] != "tg:98765"
    assert "tg:98765" not in str(store.rows[0])


def test_click_rejects_unknown_partner(api: tuple[TestClient, FakeStore]) -> None:
    client, store = api
    resp = client.post(
        "/api/v1/referral/click",
        json={"partner": "evil", "code": "x", "surface": "bot"},
    )
    assert resp.status_code == 404
    assert store.rows == []


def test_click_rejects_unknown_surface(api: tuple[TestClient, FakeStore]) -> None:
    client, _ = api
    resp = client.post(
        "/api/v1/referral/click",
        json={"partner": "jupiter", "code": "x", "surface": "email"},
    )
    assert resp.status_code == 422


def test_go_redirects_only_to_allowlisted_host(
    api: tuple[TestClient, FakeStore],
) -> None:
    client, store = api
    resp = client.get(
        "/api/v1/referral/go/gmgn",
        params={"code": "rugmunch", "surface": "scan_quick"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["location"].startswith("https://gmgn.ai/")
    assert resp.headers["cache-control"] == "no-store"
    assert store.rows[0]["surface"] == "scan_quick"


def test_go_rejects_open_redirect_attempts(api: tuple[TestClient, FakeStore]) -> None:
    client, store = api
    assert (
        client.get(
            "/api/v1/referral/go/evil", params={"code": "x"}, follow_redirects=False
        ).status_code
        == 404
    )
    assert (
        client.get(
            "/api/v1/referral/go/jupiter",
            params={"code": "//evil.example", "surface": "frontend"},
            follow_redirects=False,
        ).status_code
        == 422
    )
    assert store.rows == []


def test_go_still_redirects_when_the_write_fails(
    api: tuple[TestClient, FakeStore],
) -> None:
    client, store = api
    store.fail = True
    resp = client.get(
        "/api/v1/referral/go/padre", params={"code": "crm"}, follow_redirects=False
    )
    assert resp.status_code == 302
    assert resp.headers["location"].startswith("https://trade.padre.gg/")


def test_stats_requires_configuration_and_returns_buckets(
    api: tuple[TestClient, FakeStore],
) -> None:
    client, _ = api
    resp = client.get(
        "/api/v1/referral/stats", params={"partner": "jupiter", "days": 7}
    )
    assert resp.status_code == 200
    assert resp.json()["buckets"][0]["partner"] == "jupiter"
