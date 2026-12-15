"""Telegram-native rendering of a scanner result.

One function — :func:`scan_card` — turns a scanner result dict (payload of
``POST /api/v2/scanner/token/scan``) or a ``ScanResult`` into a fixed-shape
card: an HTML body for ``parse_mode="HTML"`` and a plain-text fallback for the
retry path when Telegram rejects the markup.

Two rules govern this module, both learned from production alert failures:

1. **Never invent a number.** A missing enrichment renders as ``unknown``, not
   ``0`` — a card reading "liquidity $0" on a live token is a false rug call.
2. **The verdict and the numbers are never truncated.** Telegram rejects a
   message over 4,096 characters with HTTP 400 and the whole alert is lost, so
   only the flag list is shortened, and it says how many flags it dropped.
"""

from __future__ import annotations

import html
from dataclasses import dataclass
from typing import Any

from app.domains.referral.links import affiliate_links
from app.domains.telegram.scan_card_fields import (
    field,
    flags,
    link,
    metrics,
    severity,
    symbol,
    verdict,
)

MAX_CHARS = 4096


@dataclass(frozen=True)
class ScanCard:
    """Rendered card: HTML body, plain-text fallback, and their sizes."""

    html: str
    text: str

    def __len__(self) -> int:
        return len(self.html)


def esc(value: object) -> str:
    """Escape for ``parse_mode="HTML"``. Quotes are left alone — no attributes."""
    return html.escape(str(value), quote=False)


def _flag_lines(rows: list[tuple[str, str]], escape: Any, html_mode: bool) -> list[str]:
    if not rows:
        return ["None recorded."]
    if not html_mode:
        return [f"- [{status}] {reason}" for reason, status in rows]
    return [f"• [{escape(status)}] {escape(reason)[:120]}" for reason, status in rows]


def _affiliate_lines(
    address: str, chain_raw: str, escape: Any, html_mode: bool
) -> list[str]:
    affiliates = affiliate_links(address, chain_raw)
    if not affiliates:
        return []
    if html_mode:
        return [
            f'<a href="{escape(str(row["url"]))}">{escape(str(row["label"]))}</a>'
            for row in affiliates
        ]
    return [f"{row['label']}: {row['url']}" for row in affiliates]


def _link_line(result: dict, address: str, escape: Any, html_mode: bool) -> str:
    label, url = link(result, address)
    if html_mode:
        return f'<a href="{escape(url)}">{label}</a>'
    return f"{label}: {url}"


def _render(
    result: dict,
    address: str,
    rows: list[tuple[str, str]],
    dropped: int,
    html_mode: bool,
) -> str:
    """One renderer, two emitters — the plain-text path must mirror the HTML path."""
    escape = esc if html_mode else str
    bold = (lambda s: f"<b>{s}</b>") if html_mode else (lambda s: s)
    chain = str(result.get("chain", "unknown")).upper()
    head = f"${escape(symbol(result, address))} · {escape(chain)} · {severity(result)}"
    address_line = f"<code>{escape(address)}</code>" if html_mode else address
    out = [bold(head), address_line, ""]
    out.extend(
        f"{bold(label + ':')} {escape(value)}" for label, value in verdict(result)
    )
    block = "\n".join(
        f"{name:<14}{escape(value)[:44]}" for name, value in metrics(result)
    )
    out.extend([f"<pre>{block}</pre>" if html_mode else block, bold("Flags")])
    out.extend(_flag_lines(rows, escape, html_mode))
    if dropped:
        out.append(f"… {dropped} more flag(s), see full report.")
    out.extend(["", _link_line(result, address, escape, html_mode)])
    chain_raw = str(result.get("chain", ""))
    affiliates = _affiliate_lines(address, chain_raw, escape, html_mode)
    if affiliates:
        out.append("")
        out.extend(affiliates)
    return "\n".join(out)


def scan_card(token: object, max_chars: int = MAX_CHARS) -> ScanCard:
    """Render a scanner result as a Telegram HTML card plus a plain-text fallback.

    ``token`` is the scan payload dict (or anything with the same keys, e.g.
    ``ScanResult.__dict__``). Only the flag list is ever shortened; the verdict
    block and the metric block are always emitted in full.
    """
    result = token if isinstance(token, dict) else getattr(token, "__dict__", {}) or {}
    address = str(
        field(
            result,
            "token_address",
            default=field(
                result, "token", default=field(result, "address", default="unknown")
            ),
        )
    )
    full = flags(result)
    kept, dropped = full, 0
    body = _render(result, address, kept, dropped, True)
    while len(body) > max_chars and len(kept) > 1:
        kept = kept[: max(1, len(kept) // 2)]
        dropped = len(full) - len(kept)
        body = _render(result, address, kept, dropped, True)
    if len(body) > max_chars:
        kept, dropped = [], len(full)
        body = _render(result, address, kept, dropped, True)
    return ScanCard(html=body, text=_render(result, address, kept, dropped, False))
