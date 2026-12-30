"""Hacker News pain-point & Show HN scraper via the official Algolia HN Search API.

Why Hacker News Algolia API?
- Official, completely free, requires zero API keys.
- Never blocks GitHub Actions / datacenter IPs (unlike unauthenticated Reddit endpoints).
- High signal-to-noise ratio for B2B/developer/SaaS pain points ("Ask HN", "alternative",
  "too expensive", "looking for a tool") and validated indie launches ("Show HN").
"""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta, timezone
from html import unescape
from typing import Any

from scrapers.base import BaseScraper, RawSignal, build_http_session

logger = logging.getLogger(__name__)

HN_ALGOLIA_SEARCH_URL = "https://hn.algolia.com/api/v1/search"


def _clean_html(text: str) -> str:
    cleaned = re.sub(r"<[^>]+>", " ", text or "")
    cleaned = unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


class HackerNewsScraper(BaseScraper):
    """Fetches high-signal Ask HN pain points and trending Show HN tools."""

    name = "hacker_news"

    def __init__(
        self,
        keywords: list[str] | None = None,
        min_points: int = 15,
        lookback_days: int = 14,
        limit_per_query: int = 8,
        include_show_hn: bool = True,
    ) -> None:
        self.keywords = keywords or [
            "alternative",
            "too expensive",
            "is there a tool",
            "looking for an app",
        ]
        self.min_points = max(1, min_points)
        self.lookback_days = max(1, lookback_days)
        self.limit_per_query = max(1, limit_per_query)
        self.include_show_hn = include_show_hn
        self.session = build_http_session()

    def fetch(self) -> list[RawSignal]:
        since_ts = int(
            (datetime.now(timezone.utc) - timedelta(days=self.lookback_days)).timestamp()
        )
        seen_ids: set[str] = set()
        collected: list[RawSignal] = []

        # 1. Ask HN pain-point queries (demand-side signals -> great for 中转外)
        for keyword in self.keywords:
            try:
                hits = self._query_algolia(
                    query=keyword,
                    tags="ask_hn",
                    since_ts=since_ts,
                    min_points=self.min_points,
                    hits_per_page=self.limit_per_query,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("[HackerNews] Ask HN query '%s' failed: %s", keyword, exc)
                continue

            for hit in hits:
                oid = str(hit.get("objectID") or "")
                if not oid or oid in seen_ids:
                    continue
                seen_ids.add(oid)
                collected.append(self._to_signal(hit, kind="ask_hn", matched=keyword))
            time.sleep(0.25)

        # 2. General HN stories matching pricing / alternative complaints
        for keyword in ("too expensive", "alternative to"):
            try:
                hits = self._query_algolia(
                    query=keyword,
                    tags="story",
                    since_ts=since_ts,
                    min_points=max(self.min_points, 25),
                    hits_per_page=self.limit_per_query,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("[HackerNews] Story query '%s' failed: %s", keyword, exc)
                continue

            for hit in hits:
                oid = str(hit.get("objectID") or "")
                if not oid or oid in seen_ids:
                    continue
                seen_ids.add(oid)
                collected.append(self._to_signal(hit, kind="story", matched=keyword))
            time.sleep(0.25)

        # 3. High-upvoted Show HN AI/SaaS tools (supply-side -> great for 外转中)
        if self.include_show_hn:
            show_since = int((datetime.now(timezone.utc) - timedelta(days=7)).timestamp())
            for query in ("AI", "SaaS", "tool"):
                try:
                    hits = self._query_algolia(
                        query=query,
                        tags="show_hn",
                        since_ts=show_since,
                        min_points=max(self.min_points, 30),
                        hits_per_page=self.limit_per_query,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("[HackerNews] Show HN query '%s' failed: %s", query, exc)
                    continue

                for hit in hits:
                    oid = str(hit.get("objectID") or "")
                    if not oid or oid in seen_ids:
                        continue
                    seen_ids.add(oid)
                    collected.append(self._to_signal(hit, kind="show_hn", matched=query))
                time.sleep(0.25)

        collected.sort(key=lambda item: (item.score, item.comments_count), reverse=True)
        logger.info("[HackerNews] Collected %d unique HN signals.", len(collected))
        return collected[:25]

    def _query_algolia(
        self,
        query: str,
        tags: str,
        since_ts: int,
        min_points: int,
        hits_per_page: int,
    ) -> list[dict[str, Any]]:
        params = {
            "query": query,
            "tags": tags,
            "numericFilters": f"created_at_i>{since_ts},points>={min_points}",
            "hitsPerPage": str(hits_per_page),
        }
        resp = self.session.get(HN_ALGOLIA_SEARCH_URL, params=params, timeout=20)
        resp.raise_for_status()
        return list(resp.json().get("hits") or [])

    def _to_signal(self, hit: dict[str, Any], kind: str, matched: str) -> RawSignal:
        oid = str(hit.get("objectID") or "")
        title = (hit.get("title") or "").strip()
        story_text = _clean_html(hit.get("story_text") or "")
        hn_url = f"https://news.ycombinator.com/item?id={oid}"
        ext_url = (hit.get("url") or "").strip()

        if kind == "show_hn":
            market = "Overseas (Hacker News Show HN)"
            desc = story_text or f"{title} ({ext_url})" if ext_url else title
        elif kind == "ask_hn":
            market = "Overseas (Hacker News Ask HN)"
            desc = story_text or title
        else:
            market = "Overseas (Hacker News)"
            desc = story_text or (f"{title} — {ext_url}" if ext_url else title)

        return RawSignal(
            source=self.name,
            source_market=market,
            title=title,
            description=desc[:900],
            url=hn_url,
            score=int(hit.get("points") or 0),
            comments_count=int(hit.get("num_comments") or 0),
            tags=[kind, matched],
            created_at=hit.get("created_at") or datetime.now(timezone.utc).isoformat(),
            extra={
                "kind": kind,
                "matched_query": matched,
                "external_url": ext_url,
                "author": hit.get("author") or "",
            },
        )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    scraper = HackerNewsScraper()
    rows = scraper.fetch()
    print(f"Fetched {len(rows)} Hacker News signals.")
    for r in rows[:5]:
        print(f"- [{r.score}] ({r.source_market}) {r.title} -> {r.url}")
