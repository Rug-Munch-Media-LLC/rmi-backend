"""content_feed_items — the payload -> item projection, exercised without Qdrant."""

from __future__ import annotations

from app.services.content_feed_items import build_item


def test_news_family_uses_story_summary_and_title() -> None:
    payload = {
        "story_id": "s-1",
        "title": "Exploit drains bridge",
        "story": {"summary": "An attacker drained the bridge in one tx."},
        "source": "The Block",
        "composite_score": 91,
        "url": "https://example.test/a",
        "severity": "high",
    }
    item = build_item(payload, "news_v2")

    assert item["id"] == "s-1"
    assert item["title"] == "Exploit drains bridge"
    assert item["content"] == "An attacker drained the bridge in one tx."
    assert item["severity"] == "high"
    assert item["category"] == "news_v2"
    assert item["_score"] == 0.91


def test_social_family_derives_title_from_body() -> None:
    payload = {"content": "Line one of a post.\nLine two.", "rerank_score": 0.6}
    item = build_item(payload, "social_intel")

    assert item["title"] == "Line one of a post"
    assert item["content"].startswith("Line one")
    assert item["author"] == "Rug Munch Intel"
    assert item["sourceLabel"] == "social_intel"
    assert item["id"].startswith("social_intel-")


def test_score_bands_and_floor() -> None:
    assert build_item({}, "news_v2")["_score"] == 0.0
    assert build_item({"value": 0.9}, "x")["_score"] == 0.9
    assert build_item({"composite_score": 150}, "x")["_score"] == 1.0
    assert build_item({"rerank_score": -2}, "x")["_score"] == 0.0


def test_unknown_severity_falls_back_to_band() -> None:
    assert build_item({"severity": "apocalyptic"}, "x")["severity"] == "info"
    assert build_item({"severity": "critical"}, "x")["severity"] == "critical"
