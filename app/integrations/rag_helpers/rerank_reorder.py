"""reorder_by_relevance — order retrieved hits by the reranker's scores.

Split out of rerank.py so that module keeps ONE public entry point (fleet R0);
rerank.py re-exports this name for its existing importers.
"""

from __future__ import annotations

from typing import Any


def reorder_by_relevance(
    items: list[Any], reranked: list[dict[str, Any]], top_n: int
) -> list[Any]:
    """Reorder *items* (index-aligned with the rerank request) by Qwen3
    relevance, mutating each item's ``final_score`` and
    ``metadata["rerank_score"]``.

    Args:
        items: Retrieved hit objects (duck-typed: need ``final_score`` and
            ``metadata`` attributes).
        reranked: Output of :func:`rerank_results` (``index`` + ``relevance_score``).
        top_n: Truncate the reordered list to this many items.

    Returns:
        Reordered items (``[]`` when nothing survived the ``> 0.0`` filter).
    """
    ordered: list[Any] = []
    for item in sorted(reranked, key=lambda x: -x["relevance_score"]):
        idx = item["index"]
        if 0 <= idx < len(items):
            hit = items[idx]
            score = float(item["relevance_score"])
            hit.final_score = score
            hit.metadata = {**hit.metadata, "rerank_score": round(score, 4)}
            ordered.append(hit)
    return ordered[:top_n]
