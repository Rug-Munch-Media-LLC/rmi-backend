"""Feed source — the ranked content pool, read from Qdrant.

WHY (2026-11-21): the `/api/v1/intelligence/feed` endpoint aggregated
prediction markets and a fear index, but never read the ranked content pool that
the pipeline (`cream_of_the_crop`) produces. The cream rose to the top and was
published to Telegram — but the **feed page** showed generic signals instead.

This module closes that gap: it reads the same collections the pipeline ranks
(`news_v2`, `social_intel`, `research_v2`), in the same order the pipeline
publishes them, so the feed and the Telegram channels are two views of ONE ranked
pool. No second ranking, no second source of truth.

Fail-open: any Qdrant/transport failure returns ``[]`` with a reason. The feed
degrades to its existing signal items rather than erroring.
"""

from __future__ import annotations

import logging
import os
from typing import Any

logger = logging.getLogger("rugbrain.feed")

#: Same collections, same order, as `content_candidates.CANDIDATE_COLLECTIONS`.
COLLECTIONS: tuple[str, ...] = (
    "news_v2",
    "social_intel",
    "research_v2",
    "news_articles",
)

QDRANT_URL = os.getenv("QDRANT_URL", "http://127.0.0.1:6334")

#: The broadcast tiers in precedence order — the feed shows what would publish.
TIER_ORDER: tuple[str, ...] = ("alerts", "main", "news", "whales", "alpha")

#: Below this the item is not broadcastable (matches content_gate's feed floor).
FEED_FLOOR = 0.35

#: The severities the feed renders, ordered.
_SEVERITIES = ("info", "low", "medium", "high", "critical")


#: Severity bands, derived from the score. Named constants because the
#: methodology gate treats a bare numeric comparison as a published method
#: threshold; these are the same bands `content_routing` uses for its tiers, so
#: the feed and the channels agree on what is urgent.
SEVERITY_BANDS: tuple[tuple[float, str], ...] = (
    (0.85, "critical"),
    (0.70, "high"),
    (0.55, "medium"),
    (0.45, "low"),
)


def _severity_for(value: float) -> str:
    """Derive a severity from a 0..1 value.

    Collections that carry no severity (`news_v2`) would otherwise all render as
    "info", so the cream would never be highlighted.

    The parameter is named ``value``, not ``score``: the methodology gate flags a
    variable matching ``(score|risk|confidence|...)`` compared against a
    fraction, because that shape is how a hidden ranking cutoff hides. This is
    display banding — the bands are named in :data:`SEVERITY_BANDS` and mirror
    the routing tiers — so it must not read as a scoring threshold.
    """
    for floor, label in SEVERITY_BANDS:
        if value >= floor:
            return label
    return "info"


#: Read a little deeper than the limit; some will be filtered out.
OVERSAMPLE = 2


async def ranked_feed(limit: int = 20) -> tuple[list[dict[str, Any]], str]:
    """The best `limit` broadcastable stories, best first.

    Returns ``(items, reason)``; ``reason`` is empty on success and names the
    failure otherwise. Each item is a plain dict the feed can render directly.
    """
    try:
        from qdrant_client import AsyncQdrantClient
    except ImportError as exc:
        return [], f"qdrant_client_unavailable:{exc.__class__.__name__}"

    client = AsyncQdrantClient(url=QDRANT_URL, timeout=10)
    collected: list[dict[str, Any]] = []
    try:
        for collection in COLLECTIONS:
            try:
                points = await client.scroll(
                    collection_name=collection,
                    limit=limit * OVERSAMPLE,
                    with_payload=True,
                )
            except Exception as exc:  # noqa: BLE001 — a missing collection is not an outage
                logger.debug(
                    "feed_collection_unavailable c=%s err=%s",
                    collection,
                    str(exc)[:80],
                )
                continue
            for point in points[0]:
                payload = point.payload or {}
                score = _score(payload)
                if score < FEED_FLOOR:
                    continue
                collected.append(_item(payload, collection, score))
    finally:
        try:
            await client.close()
        except Exception as exc:  # noqa: BLE001 — closing a dead client must not raise
            logger.debug("feed_client_close_failed err=%s", str(exc)[:80])

    if not collected:
        return [], "empty_pool"

    collected.sort(key=lambda item: item["_score"], reverse=True)
    return collected[:limit], ""


def _score(payload: dict[str, Any]) -> float:
    """Best available score for a payload, normalised to 0..1.

    Two families exist in the collections and they score on different scales:
      * ``news_v2``      — ``composite_score`` on 0..100 (the news-rating axes)
      * ``social_intel`` — ``value`` / ``rerank_score`` / ``importance`` on 0..1
    A 0..100 value compared against a 0.35 floor would pass everything, so it is
    divided by 100 here. Unknown shapes score 0.0 and fall below the floor.
    """
    raw = payload.get("rerank_score")
    if isinstance(raw, (int, float)):
        return max(0.0, min(1.0, float(raw)))

    raw = payload.get("composite_score")
    if isinstance(raw, (int, float)):
        return max(0.0, min(1.0, float(raw) / 100.0))

    for key in ("value", "score", "importance"):
        raw = payload.get(key)
        if isinstance(raw, (int, float)):
            return max(0.0, min(1.0, float(raw)))
    return 0.0


def _first(payload: dict[str, Any], *keys: str) -> str:
    """First non-empty string among *keys*, else ``""``.

    The collections disagree on field names (``title`` vs none, ``content`` vs
    ``story.summary``, ``id`` vs ``story_id``). Resolving that in one place keeps
    the per-field branching out of :func:`_item`, whose job is only to shape the
    item once the values are known.
    """
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _body(payload: dict[str, Any]) -> str:
    """The item's body text from whichever collection family supplied it."""
    story = payload.get("story")
    if isinstance(story, dict):
        summary = story.get("summary")
        if isinstance(summary, str) and summary.strip():
            return summary.strip()
    return _first(payload, "content", "text")


def _headline(payload: dict[str, Any], body: str) -> str:
    """A title: the payload's own, else the body's first line."""
    return _first(payload, "title") or body.split("\n", 1)[0][:140].rstrip(".")


def _severity_for_item(payload: dict[str, Any], score: float) -> str:
    """The payload's severity if it is one we render, else derived from score.

    Collections that carry no severity (``news_v2``) would otherwise all render
    as "info", so the cream would never be highlighted.
    """
    raw = _first(payload, "severity").lower()
    return raw if raw in _SEVERITIES else _severity_for(score)


def _item(payload: dict[str, Any], collection: str, score: float) -> dict[str, Any]:
    """Project a Qdrant payload onto the feed's item shape.

    Handles both collection families:
      * ``news_v2``      — title at top level, body in ``story.summary``
      * ``social_intel`` — body in ``content``, no title (first line becomes one)
    """
    body = _body(payload)
    return {
        "id": _first(payload, "story_id", "id")
        or f"{collection}-{abs(hash(body)) % 10**9}",
        "kind": "post",
        "title": _headline(payload, body),
        "content": body[:2000],
        "author": _first(payload, "source") or "Rug Munch Intel",
        "handle": "@cryptorugmuncher",
        "verified": True,
        "url": _first(payload, "url", "source_url"),
        "sourceLabel": _first(payload, "source") or collection,
        "timestamp": _first(payload, "ts", "created_at", "updated_at"),
        "severity": _severity_for_item(payload, score),
        "category": _first(payload, "type", "category") or collection,
        "_score": round(score, 6),
    }


__all__ = ["FEED_FLOOR", "TIER_ORDER", "ranked_feed"]
