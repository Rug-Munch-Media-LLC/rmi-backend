"""Feed source — the ranked content pool, read from Qdrant.

WHY (2026-11-21): the `/api/v1/intelligence/feed` endpoint aggregated
prediction markets and a fear index, but never read the ranked content pool that
the pipeline (`cream_of_the_crop`) produces. This module closes that gap: it
reads the same collections the pipeline ranks (`news_v2`, `social_intel`,
`research_v2`), in the same order the pipeline publishes them, so the feed and
the Telegram channels are two views of ONE ranked pool.

Fail-open: any Qdrant/transport failure returns ``[]`` with a reason. The feed
degrades to its existing signal items rather than erroring.

SPLIT (2026-12-05): payload -> item shaping lives in ``content_feed_items`` so
this module stays a reader and stays under the 200-line structural ceiling.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from app.services.content_feed_items import build_item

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
    try:
        collected = await _collect(client, limit)
    finally:
        try:
            await client.close()
        except Exception as exc:  # noqa: BLE001 — closing a dead client must not raise
            logger.debug("feed_client_close_failed err=%s", str(exc)[:80])

    if not collected:
        return [], "empty_pool"

    collected.sort(key=lambda item: item["_score"], reverse=True)
    return collected[:limit], ""


async def _collect(client: Any, limit: int) -> list[dict[str, Any]]:
    """Scroll every feed collection and keep the items above the floor.

    A missing or unreadable collection is logged and skipped, never fatal: the
    feed is a view over several pools and one pool's outage must not empty it.
    """
    collected: list[dict[str, Any]] = []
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
            item = build_item(point.payload or {}, collection)
            if item["_score"] >= FEED_FLOOR:
                collected.append(item)
    return collected


__all__ = ["FEED_FLOOR", "TIER_ORDER", "ranked_feed"]
