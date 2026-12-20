"""Embedding utilities — SiliconFlow primary, rugbrain HTTP fallback.

Primary embedder (2026-08-29 embed consolidation): SiliconFlow
Qwen/Qwen3-Embedding-8B via POST /v1/embeddings — native 4096-dim, the SAME
model family the corpus was built with, so vectors stay index-compatible with
every rmi-qdrant-v2 collection (verified 4096-dim Cosine on all of them).

Fallback ladder (in order):
  1. SiliconFlow API       (Qwen/Qwen3-Embedding-8B, 4096d) — CANONICAL primary
  2. rugbrain /api/v1/embed (RAG_API_URL — itself runs SiliconFlow-primary)
  3. returns [] (caller degrades; no hash fallback)

Dimension MUST match rugbrain's EMBEDDING_DIM and the Qdrant collection.
"""

import logging
import os
from typing import Final

import httpx

logger = logging.getLogger(__name__)

EMBED_MODEL_NAME: Final = "qwen3-embedding-8b"
EMBEDDING_DIM: Final = 4096

# SiliconFlow primary lane (same model family as local :8004 ⇒ same vector space).
SILICONFLOW_EMBED_URL: Final = os.getenv(
    "SILICONFLOW_EMBED_URL", "https://api.siliconflow.com/v1/embeddings"
)
SILICONFLOW_EMBED_MODEL: Final = os.getenv(
    "SILICONFLOW_EMBED_MODEL", "Qwen/Qwen3-Embedding-8B"
)

# Secrets-file fallback for the SiliconFlow lane (env var wins). Mirrors the
# pattern in rugbrain multi_embedder + rmi-codebase-mcp.
_DEV_SKIP_LOAD = object()


def _siliconflow_key() -> str:
    """Resolve the SiliconFlow API key: env var first, secrets-file fallback."""
    val = os.getenv("SILICONFLOW_API_KEY", "").strip()
    if val:
        return val
    for path in (
        os.getenv("SILICONFLOW_KEY_FILE", ""),
        "/run/secrets/siliconflow_api_key",
    ):
        if not path:
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                key = fh.read().strip()
            if key:
                return key
        except OSError:
            continue
    return ""


def _resize(vec: list[float], dim: int = EMBEDDING_DIM) -> list[float]:
    """L2-normalize a vector and enforce the collection dim (4096).

    Larger-than-target vectors are MRL-truncate-down + renormalize (mirrors
    rugbrain dim_policy); undersized vectors fail loud per T04.
    """
    if len(vec) > dim:
        cut = vec[:dim]
        norm = sum(x * x for x in cut) ** 0.5
        vec = [x / norm for x in cut] if norm else cut
    if len(vec) != dim:
        raise ValueError(f"embedding dim mismatch: got {len(vec)}, expected {dim}")
    return vec


class RAGUnavailableError(Exception):
    """RAG system is unavailable."""


async def _siliconflow_embed(text: str) -> list[float] | None:
    """Embed via SiliconFlow primary lane. None on any failure (fall through)."""
    key = _siliconflow_key()
    if not key:
        return None
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                SILICONFLOW_EMBED_URL,
                json={"model": SILICONFLOW_EMBED_MODEL, "input": [text[:32000]]},
                headers={"Authorization": f"Bearer {key}"},
            )
            if r.status_code != 200:
                logger.debug("siliconflow_embed_http_%s", r.status_code)
                return None
            data = r.json().get("data", [])
            if not data:
                return None
            vec = data[0].get("embedding")
            if not vec or not isinstance(vec, list):
                return None
            return _resize(vec)
    except Exception as exc:
        logger.debug("siliconflow_embed_failed: %s", exc)
        return None


async def _rugbrain_embed(text: str) -> list[float]:
    """Fall back to rugbrain POST /api/v1/embed (itself SiliconFlow-primary)."""
    api_url = os.getenv("RAG_API_URL", "http://rugbrain-api:8012/api/v1")
    api_key = os.getenv("RMI_RAG_API_KEY", "")
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                f"{api_url}/embed",
                json={"text": text[:32000]},
                headers={"X-API-Key": api_key},
            )
            if r.status_code == 200:
                return _resize(r.json().get("embedding", []))
    except Exception as exc:
        logger.debug("rugbrain_embed_failed: %s", exc)
    return []


async def get_embedding(text: str, model: str = "") -> list[float]:
    """Get an embedding vector — SiliconFlow primary, rugbrain fallback.

    Returns a 4096-dim float list, or [] when every lane fails (caller
    degrades; no hash fallback per T04).
    """
    if not text or not text.strip():
        return []

    vec = await _siliconflow_embed(text)
    if vec is not None:
        return vec
    return await _rugbrain_embed(text)
