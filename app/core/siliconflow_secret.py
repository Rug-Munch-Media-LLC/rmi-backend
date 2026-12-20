"""siliconflow_secret.py — ONE resolver for the SiliconFlow API key.

Env var first (SILICONFLOW_API_KEY), then a secrets file (SILICONFLOW_KEY_FILE
or /run/secrets/siliconflow_api_key). One module so the RAG/embedding callers
stop hand-rolling (and re-complexifying) the same fallback chain.
"""

from __future__ import annotations

import os

#: File fallbacks after the env var; the KEY_FILE override comes first.
_SECRET_PATHS = ("/run/secrets/siliconflow_api_key",)


def _read_secret(path: str) -> str:
    """The file's stripped content, or '' when unreadable or empty."""
    if not path:
        return ""
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def siliconflow_api_key() -> str:
    """Resolve the SiliconFlow API key: env var first, secrets-file fallback."""
    env = os.getenv("SILICONFLOW_API_KEY", "").strip()
    if env:
        return env
    for path in (os.getenv("SILICONFLOW_KEY_FILE", ""), *_SECRET_PATHS):
        secret = _read_secret(path)
        if secret:
            return secret
    return ""
