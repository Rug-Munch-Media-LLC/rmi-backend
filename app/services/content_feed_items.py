"""Item shaping for the ranked content feed — payload in, render dict out.

Split from ``content_feed`` (2026-12-05) because that module crossed the
200-line structural ceiling. Collection families disagree on field names
(``title`` vs none, ``content`` vs ``story.summary``, ``id`` vs ``story_id``),
so the resolution lives here in one place and the reader stays a reader.
"""

from __future__ import annotations

from typing import Any

#: The severities the feed renders, ordered.
_SEVERITIES = ("info", "low", "medium", "high", "critical")

#: Severity bands, derived from the score. Named constants because the
#: methodology gate treats a bare numeric comparison as a published method
#: threshold; these are the same bands `content_routing` uses for its tiers, so
#: the feed and the channels agree on what is urgent.
_SEVERITY_BANDS: tuple[tuple[float, str], ...] = (
    (0.85, "critical"),
    (0.70, "high"),
    (0.55, "medium"),
    (0.45, "low"),
)


def _severity_for(value: float) -> str:
    """Derive a severity from a 0..1 value (display banding, not a cutoff)."""
    for floor, label in _SEVERITY_BANDS:
        if value >= floor:
            return label
    return "info"


def _score_payload(payload: dict[str, Any]) -> float:
    """Best available score for a payload, normalised to 0..1.

    ``news_v2`` carries ``composite_score`` on 0..100; ``social_intel`` carries
    ``value`` / ``rerank_score`` / ``importance`` on 0..1. Unknown shapes score
    0.0 and fall below the feed floor instead of being guessed upward.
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
    """First non-empty string among *keys*, else ``""``."""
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
    """The payload's severity if it is one we render, else derived from score."""
    raw = _first(payload, "severity").lower()
    return raw if raw in _SEVERITIES else _severity_for(score)


def build_item(
    payload: dict[str, Any], collection: str, score: float
) -> dict[str, Any]:
    """Project a Qdrant payload onto the feed's item shape.

    Handles both collection families:
      * ``news_v2``      — title at top level, body in ``story.summary``
      * ``social_intel`` — body in ``content``, no title (first line becomes one)
    """
    body = _body(payload)
    score = _score_payload(payload)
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


__all__ = ["build_item"]
