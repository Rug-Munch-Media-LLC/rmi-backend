"""Deliver ONE persisted scan alert to the public alerts channel.

The ingest route persists; this module posts. Routing is deliberately narrow:
a scan finding has exactly one surface (``SCAN_ALERT_CHANNELS`` →
``alerts_channel`` → @rmialerts), so it can never fan out to alpha, news or the
main channel by accident. The per-channel gate (``RMI_CHANNEL_DRY_RUN_ALERTS``)
decides whether that surface is live — unset means dry, and this module has no
override that could bypass it.

The send goes through the Bot API transport (``alert_hooks.send_alert``), the
same path the bot uses for channel posts. The Telegram message id is returned,
so a delivery can be pointed at rather than assumed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.core.channel_gate import is_live
from app.core.logging import get_logger
from app.domains.alerts.models import PlatformAlert
from app.domains.alerts.publisher import CHANNEL_GATE_ROLE, SCAN_ALERT_CHANNELS
from app.domains.alerts.telegram_transport import (
    channel_ids_from_env,
    format_alert_message,
)
from app.domains.referral.links import affiliate_links
from app.domains.telegram.alert_hooks import send_alert

if TYPE_CHECKING:
    from collections.abc import Mapping

logger = get_logger("alerts.scan_delivery")


def _alert_from_row(row: Mapping[str, Any]) -> PlatformAlert:
    return PlatformAlert(
        id=row.get("alert_id"),
        severity=row.get("severity") or "high",
        category="scanner",
        title=row.get("title") or "",
        body=row.get("description") or "",
        token_address=row.get("token_id"),
        chain=row.get("chain"),
        source="scanner",
    )


def _affiliate_suffix(token_id: str, chain: str) -> str:
    links = affiliate_links(token_id, chain)
    if not links:
        return ""
    rendered = " · ".join(
        f'<a href="{link["url"]}">{link["label"]}</a>' for link in links
    )
    return "\n" + rendered


def _delivery_result(
    channel: str, role: str, chat_id: Any, text: str
) -> dict[str, Any]:
    return {
        "channel": channel,
        "role": role,
        "gate": f"RMI_CHANNEL_DRY_RUN_{role.upper()}",
        "chat_id": chat_id,
        "live": is_live(role),
        "sent": False,
        "message_id": None,
        "link": None,
        "text": text,
    }


def _first_ok(response: Mapping[str, Any]) -> dict[str, Any] | None:
    return next((r for r in response.get("results") or [] if r.get("ok")), None)


def _error_of(response: Mapping[str, Any]) -> Any:
    results = response.get("results") or [{}]
    return response.get("error") or results[0].get("error")


def _message_link(chat_id: Any, message_id: Any) -> str | None:
    if not message_id:
        return None
    return f"https://t.me/{str(chat_id).lstrip('@')}/{message_id}"


async def _deliver(
    result: dict[str, Any], channel: str, chat_id: Any
) -> dict[str, Any]:
    response = await send_alert(
        result["text"], chat_id=str(chat_id), alert_type="scanner"
    )
    delivered = _first_ok(response)
    if delivered is None:
        result["error"] = _error_of(response)
        logger.warning(
            "scan_delivery_failed", chan=channel, err=str(result["error"])[:120]
        )
        return result
    message_id = delivered.get("message_id")
    result.update(
        sent=True,
        message_id=message_id,
        link=_message_link(chat_id, message_id),
    )
    logger.info("scan_delivery_sent", chan=channel, message_id=message_id)
    return result


async def deliver_scan_alert(row: Mapping[str, Any]) -> dict[str, Any]:
    """Post one ``alerts`` row to the single scan-alert target.

    ``row`` is a persisted alert (the shape ``postgres_store`` writes). Returns
    the resolved channel, whether the gate let it through, the Telegram
    ``message_id`` and the ``t.me`` link; nothing is sent while the role is dry.
    """
    channel = next(iter(SCAN_ALERT_CHANNELS))
    role = CHANNEL_GATE_ROLE[channel]
    chat_id = channel_ids_from_env().get(channel)
    text = format_alert_message(_alert_from_row(row))
    text += _affiliate_suffix(
        str(row.get("token_id") or ""), str(row.get("chain") or "")
    )
    result = _delivery_result(channel, role, chat_id, text)
    if chat_id is None or not result["live"]:
        logger.info("scan_delivery_skipped", chan=channel, live=result["live"])
        return result
    return await _deliver(result, channel, chat_id)
