"""Multi-channel Webhook dispatcher (Feishu / Discord / Telegram).

All credentials are injected from environment variables / GitHub Secrets.
Unconfigured channels are silently skipped.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import time
from typing import Any

import requests

from analyzer.llm_evaluator import DailyReportPayload
from config import Settings

logger = logging.getLogger(__name__)


def _build_digest_lines(report: DailyReportPayload, top_n: int = 5) -> list[str]:
    lines = [
        f"📡 Cross-Market Radar 每日套利雷达 ({report.date})",
        f"原始信号 {report.total_raw_signals} 条 → 精选商机 {report.total_opportunities} 条",
    ]
    if report.summary:
        lines.append(f"🧭 今日趋势：{report.summary}")
    lines.append("")

    for idx, opp in enumerate(report.opportunities[:top_n], start=1):
        lines.append(
            f"{idx}. 【{opp.arbitrage_direction} | 难度 {opp.mvp_difficulty}/5 | {opp.monetization_model}】{opp.project_name}"
        )
        lines.append(f"   痛点：{opp.core_pain_point[:90]}")
        lines.append(f"   积分包：{opp.credit_pack_idea[:90]}")
    return lines


def _feishu_sign(secret: str, timestamp: str) -> str:
    string_to_sign = f"{timestamp}\n{secret}"
    hmac_code = hmac.new(
        string_to_sign.encode("utf-8"), digestmod=hashlib.sha256
    ).digest()
    return base64.b64encode(hmac_code).decode("utf-8")


def send_feishu(
    webhook_url: str,
    report: DailyReportPayload,
    secret: str = "",
    dashboard_url: str = "",
) -> bool:
    """Push an interactive card summary to a Feishu/Lark custom bot webhook."""
    elements: list[dict[str, Any]] = []
    if report.summary:
        elements.append(
            {
                "tag": "markdown",
                "content": f"**🧭 今日趋势**\n{report.summary}",
            }
        )

    for idx, opp in enumerate(report.opportunities[:5], start=1):
        elements.append(
            {
                "tag": "markdown",
                "content": (
                    f"**{idx}. {opp.project_name}**  "
                    f"`{opp.arbitrage_direction}` · `{opp.monetization_model}` · "
                    f"MVP 难度 `{opp.mvp_difficulty}/5`\n"
                    f"- **痛点**：{opp.core_pain_point}\n"
                    f"- **积分包建议**：{opp.credit_pack_idea}"
                ),
            }
        )

    if dashboard_url:
        elements.append(
            {
                "tag": "action",
                "actions": [
                    {
                        "tag": "button",
                        "text": {"tag": "plain_text", "content": "打开完整商机看板"},
                        "type": "primary",
                        "url": dashboard_url,
                    }
                ],
            }
        )

    payload: dict[str, Any] = {
        "msg_type": "interactive",
        "card": {
            "header": {
                "title": {
                    "tag": "plain_text",
                    "content": f"📡 Cross-Market Radar 每日套利雷达 ({report.date})",
                },
                "template": "blue",
            },
            "elements": elements,
        },
    }

    if secret:
        ts = str(int(time.time()))
        payload["timestamp"] = ts
        payload["sign"] = _feishu_sign(secret, ts)

    resp = requests.post(webhook_url, json=payload, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    if data.get("code", 0) != 0 and data.get("StatusCode", 0) != 0:
        raise RuntimeError(f"Feishu API error: {data}")
    return True


def send_discord(
    webhook_url: str,
    report: DailyReportPayload,
    dashboard_url: str = "",
) -> bool:
    """Push a rich embed digest to a Discord channel webhook."""
    fields = []
    for idx, opp in enumerate(report.opportunities[:5], start=1):
        value = (
            f"**方向**：{opp.arbitrage_direction} | **模式**：{opp.monetization_model} | "
            f"**MVP 难度**：{opp.mvp_difficulty}/5\n"
            f"**痛点**：{opp.core_pain_point[:140]}\n"
            f"**积分包**：{opp.credit_pack_idea[:140]}"
        )
        fields.append(
            {
                "name": f"{idx}. {opp.project_name}",
                "value": value[:1024],
                "inline": False,
            }
        )

    embed: dict[str, Any] = {
        "title": f"📡 Cross-Market Radar 每日套利雷达 ({report.date})",
        "description": (
            report.summary
            or f"共抓取 {report.total_raw_signals} 条信号，提炼出 {report.total_opportunities} 个跨市场商机。"
        ),
        "color": 0x38BDF8,
        "fields": fields,
        "footer": {"text": f"Model: {report.model}"},
    }
    if dashboard_url:
        embed["url"] = dashboard_url

    resp = requests.post(webhook_url, json={"embeds": [embed]}, timeout=15)
    resp.raise_for_status()
    return True


def send_telegram(
    bot_token: str,
    chat_id: str,
    report: DailyReportPayload,
    dashboard_url: str = "",
) -> bool:
    """Push a concise daily digest via Telegram Bot API."""
    lines = _build_digest_lines(report, top_n=5)
    if dashboard_url:
        lines.extend(["", f"🔗 查看完整看板：{dashboard_url}"])

    text = "\n".join(lines)[:4000]
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    resp = requests.post(
        url,
        json={
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": True,
        },
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram API error: {data}")
    return True


def dispatch_notifications(settings: Settings, report: DailyReportPayload) -> list[str]:
    """Send notifications to all configured webhook channels and return succeeded names."""
    sent: list[str] = []

    if settings.feishu_webhook_url:
        try:
            send_feishu(
                settings.feishu_webhook_url,
                report,
                secret=settings.feishu_webhook_secret,
                dashboard_url=settings.dashboard_url,
            )
            sent.append("feishu")
            logger.info("[Notifier] Feishu notification sent.")
        except Exception as exc:  # noqa: BLE001
            logger.error("[Notifier] Feishu notification failed: %s", exc)

    if settings.discord_webhook_url:
        try:
            send_discord(
                settings.discord_webhook_url,
                report,
                dashboard_url=settings.dashboard_url,
            )
            sent.append("discord")
            logger.info("[Notifier] Discord notification sent.")
        except Exception as exc:  # noqa: BLE001
            logger.error("[Notifier] Discord notification failed: %s", exc)

    if settings.telegram_bot_token and settings.telegram_chat_id:
        try:
            send_telegram(
                settings.telegram_bot_token,
                settings.telegram_chat_id,
                report,
                dashboard_url=settings.dashboard_url,
            )
            sent.append("telegram")
            logger.info("[Notifier] Telegram notification sent.")
        except Exception as exc:  # noqa: BLE001
            logger.error("[Notifier] Telegram notification failed: %s", exc)

    if not sent:
        logger.info("[Notifier] No webhook channels configured; skipping notification.")

    return sent
