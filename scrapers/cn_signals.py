"""China-native product & indie-maker signal scraper for CN -> Global (中转外) arbitrage.

Sources (zero API keys required, resilient per-subsource fallback):
1. V2EX Official JSON API:
   - `create` (分享创造): China's most active indie maker & AI micro-tool launchpad.
   - `ideas` (奇思妙想): Real Chinese user workflow requests & tool ideas.
2. SSPAI (少数派) Official RSS Feed:
   - Curated Chinese productivity workflows, AI tools, and utility software reviews.

These signals feed the "中转外" (China-to-Global) radar: discovering mature, high-craft
Chinese AI tools or cost-effective workflows that can be localized and monetized in USD.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from html import unescape
from typing import Any

import feedparser

from scrapers.base import BaseScraper, RawSignal, build_http_session

logger = logging.getLogger(__name__)

V2EX_NODE_API = "https://www.v2ex.com/api/topics/show.json"
SSPAI_FEED_URL = "https://sspai.com/feed"

CN_TOOL_KEYWORDS = (
    "ai",
    "llm",
    "gpt",
    "agent",
    "claude",
    "deepseek",
    "工具",
    "插件",
    "开源",
    "效率",
    "自动化",
    "工作流",
    "助手",
    "生成",
    "视频",
    "语音",
    "翻译",
    "笔记",
    "pdf",
    "ocr",
    "浏览器",
    "chrome",
    "app",
    "saas",
    "网站",
    "产品",
    "开发了",
    "做了个",
    "独立开发",
    "小工具",
    "神器",
)


def _strip_html(text: str) -> str:
    cleaned = re.sub(r"<[^>]+>", " ", text or "")
    cleaned = unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _is_relevant_cn_tool(title: str, body: str) -> bool:
    haystack = f"{title} {body[:400]}".lower()
    return any(kw in haystack for kw in CN_TOOL_KEYWORDS)


class ChinaSignalsScraper(BaseScraper):
    """Fetches China-native indie products, AI tools, and workflow ideas."""

    name = "cn_signals"

    def __init__(
        self,
        v2ex_nodes: list[str] | None = None,
        limit_per_source: int = 12,
    ) -> None:
        self.v2ex_nodes = v2ex_nodes or ["create", "ideas"]
        self.limit_per_source = max(1, limit_per_source)
        self.session = build_http_session()

    def fetch(self) -> list[RawSignal]:
        collected: list[RawSignal] = []

        for node in self.v2ex_nodes:
            try:
                items = self._fetch_v2ex_node(node)
                collected.extend(items)
                logger.info("[CNSignals] V2EX node '%s' fetched %d items.", node, len(items))
            except Exception as exc:  # noqa: BLE001
                logger.warning("[CNSignals] V2EX node '%s' failed: %s", node, exc)

        try:
            sspai_items = self._fetch_sspai_feed()
            collected.extend(sspai_items)
            logger.info("[CNSignals] SSPAI feed fetched %d items.", len(sspai_items))
        except Exception as exc:  # noqa: BLE001
            logger.warning("[CNSignals] SSPAI feed failed: %s", exc)

        collected.sort(key=lambda item: (item.comments_count, item.score), reverse=True)
        logger.info("[CNSignals] Total China-native signals collected: %d.", len(collected))
        return collected

    def _fetch_v2ex_node(self, node_name: str) -> list[RawSignal]:
        resp = self.session.get(
            V2EX_NODE_API, params={"node_name": node_name}, timeout=20
        )
        resp.raise_for_status()
        topics: list[dict[str, Any]] = resp.json() or []

        label_map = {
            "create": "China (V2EX 分享创造)",
            "ideas": "China (V2EX 奇思妙想)",
        }
        market_label = label_map.get(node_name, f"China (V2EX {node_name})")

        results: list[RawSignal] = []
        for topic in topics:
            title = (topic.get("title") or "").strip()
            content = _strip_html(topic.get("content") or "")
            url = (topic.get("url") or "").strip()
            replies = int(topic.get("replies") or 0)
            created_ts = topic.get("created")
            created_iso = (
                datetime.fromtimestamp(float(created_ts), tz=timezone.utc).isoformat()
                if created_ts
                else datetime.now(timezone.utc).isoformat()
            )

            # Skip ultra-thin posts with almost no context
            if not title or (len(title) + len(content) < 20):
                continue

            results.append(
                RawSignal(
                    source=self.name,
                    source_market=market_label,
                    title=title,
                    description=(content or title)[:900],
                    url=url,
                    score=replies,  # V2EX API exposes reply engagement count
                    comments_count=replies,
                    tags=["CN本土", f"V2EX/{node_name}"],
                    created_at=created_iso,
                    extra={
                        "subsource": f"v2ex_{node_name}",
                        "node": node_name,
                    },
                )
            )

        results.sort(key=lambda item: item.comments_count, reverse=True)
        return results[: self.limit_per_source]

    def _fetch_sspai_feed(self) -> list[RawSignal]:
        resp = self.session.get(SSPAI_FEED_URL, timeout=20)
        resp.raise_for_status()
        parsed = feedparser.parse(resp.text)

        filtered: list[RawSignal] = []
        fallback: list[RawSignal] = []

        for entry in parsed.entries:
            title = (entry.get("title") or "").strip()
            summary = _strip_html(entry.get("summary") or "")
            link = (entry.get("link") or "").strip()
            published = (
                entry.get("published")
                or entry.get("updated")
                or datetime.now(timezone.utc).isoformat()
            )
            if not title:
                continue

            signal = RawSignal(
                source=self.name,
                source_market="China (少数派)",
                title=title,
                description=(summary or title)[:900],
                url=link,
                score=0,
                comments_count=0,
                tags=["CN本土", "少数派", "效率工具"],
                created_at=published,
                extra={"subsource": "sspai_rss"},
            )
            fallback.append(signal)
            if _is_relevant_cn_tool(title, summary):
                filtered.append(signal)

        chosen = filtered if filtered else fallback
        return chosen[: self.limit_per_source]


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    scraper = ChinaSignalsScraper()
    rows = scraper.fetch()
    print(f"Fetched {len(rows)} China-native signals.")
    for r in rows[:5]:
        print(f"- [{r.score}] ({r.source_market}) {r.title} -> {r.url}")
