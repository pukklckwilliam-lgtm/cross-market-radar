"""Product Hunt daily trending AI & tools scraper.

Supports two modes automatically:
1. Official GraphQL API v2 (when ``PRODUCTHUNT_API_TOKEN`` is configured) — returns
   accurate vote counts, comments count, topics, and descriptions.
2. Public Atom feed fallback (``https://www.producthunt.com/feed``) — works with
   zero API keys so the pipeline can run immediately out of the box.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from html import unescape
from typing import Any

import feedparser

from scrapers.base import BaseScraper, RawSignal, build_http_session

logger = logging.getLogger(__name__)

PH_GRAPHQL_URL = "https://api.producthunt.com/v2/api/graphql"
PH_ATOM_FEED_URL = "https://www.producthunt.com/feed"

AI_TOOL_KEYWORDS = (
    "ai",
    "gpt",
    "llm",
    "agent",
    "copilot",
    "automation",
    "workflow",
    "saas",
    "tool",
    "generator",
    "video",
    "voice",
    "image",
    "audio",
    "pdf",
    "notion",
    "chrome",
    "extension",
    "productivity",
    "analytics",
    "marketing",
    "seo",
    "design",
    "code",
    "developer",
    "api",
    "bot",
    "assistant",
)

GRAPHQL_POSTS_QUERY = """
query TrendingPosts($first: Int!, $postedAfter: DateTime) {
  posts(order: VOTES, first: $first, postedAfter: $postedAfter) {
    edges {
      node {
        id
        name
        tagline
        description
        url
        website
        votesCount
        commentsCount
        createdAt
        topics(first: 5) {
          edges {
            node {
              name
              slug
            }
          }
        }
      }
    }
  }
}
"""


def _strip_html(text: str) -> str:
    cleaned = re.sub(r"<[^>]+>", " ", text or "")
    cleaned = unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _is_ai_or_tool(title: str, description: str, tags: list[str]) -> bool:
    haystack = f"{title} {description} {' '.join(tags)}".lower()
    return any(re.search(rf"\b{re.escape(kw)}\b", haystack) for kw in AI_TOOL_KEYWORDS)


class ProductHuntScraper(BaseScraper):
    """Scrapes trending AI & productivity tools from Product Hunt."""

    name = "product_hunt"

    def __init__(
        self,
        api_token: str = "",
        limit: int = 20,
        lookback_hours: int = 48,
        filter_ai_tools: bool = True,
    ) -> None:
        self.api_token = api_token.strip()
        self.limit = max(1, limit)
        self.lookback_hours = lookback_hours
        self.filter_ai_tools = filter_ai_tools
        self.session = build_http_session()

    def fetch(self) -> list[RawSignal]:
        if self.api_token:
            try:
                items = self._fetch_via_graphql()
                if items:
                    logger.info("[ProductHunt] Fetched %d items via GraphQL API.", len(items))
                    return items
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "[ProductHunt] GraphQL API failed (%s); falling back to Atom feed.",
                    exc,
                )

        items = self._fetch_via_atom_feed()
        logger.info("[ProductHunt] Fetched %d items via public Atom feed.", len(items))
        return items

    def _fetch_via_graphql(self) -> list[RawSignal]:
        posted_after = (
            datetime.now(timezone.utc) - timedelta(hours=self.lookback_hours)
        ).isoformat()
        headers = {
            "Authorization": f"Bearer {self.api_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        payload: dict[str, Any] = {
            "query": GRAPHQL_POSTS_QUERY,
            "variables": {
                "first": min(self.limit * 2, 50),
                "postedAfter": posted_after,
            },
        }

        response = self.session.post(
            PH_GRAPHQL_URL, json=payload, headers=headers, timeout=20
        )
        response.raise_for_status()
        body = response.json()
        if body.get("errors"):
            raise RuntimeError(f"GraphQL errors: {body['errors']}")

        edges = body.get("data", {}).get("posts", {}).get("edges", [])
        results: list[RawSignal] = []

        for edge in edges:
            node = edge.get("node") or {}
            name = (node.get("name") or "").strip()
            tagline = (node.get("tagline") or "").strip()
            description = (node.get("description") or "").strip()
            full_desc = f"{tagline} — {description}" if description and description != tagline else tagline

            topic_edges = (node.get("topics") or {}).get("edges") or []
            tags = [
                t["node"]["name"]
                for t in topic_edges
                if isinstance(t.get("node"), dict) and t["node"].get("name")
            ]

            if self.filter_ai_tools and not _is_ai_or_tool(name, full_desc, tags):
                continue

            results.append(
                RawSignal(
                    source=self.name,
                    source_market="Overseas (Product Hunt)",
                    title=name,
                    description=full_desc[:800],
                    url=node.get("url") or node.get("website") or "",
                    score=int(node.get("votesCount") or 0),
                    comments_count=int(node.get("commentsCount") or 0),
                    tags=tags,
                    created_at=node.get("createdAt")
                    or datetime.now(timezone.utc).isoformat(),
                    extra={
                        "website": node.get("website") or "",
                        "tagline": tagline,
                        "fetch_mode": "graphql",
                    },
                )
            )

        results.sort(key=lambda item: item.score, reverse=True)
        return results[: self.limit]

    def _fetch_via_atom_feed(self) -> list[RawSignal]:
        response = self.session.get(PH_ATOM_FEED_URL, timeout=20)
        response.raise_for_status()
        parsed = feedparser.parse(response.text)

        filtered: list[RawSignal] = []
        unfiltered: list[RawSignal] = []

        for idx, entry in enumerate(parsed.entries):
            title = (entry.get("title") or "").strip()
            summary = _strip_html(entry.get("summary") or "")
            # Remove boilerplate links Product Hunt includes in Atom summaries
            summary = re.sub(r"\b(Discussion|Link)\b\s*\|\s*", "", summary).strip()
            link = (entry.get("link") or "").strip()
            published = (
                entry.get("published")
                or entry.get("updated")
                or datetime.now(timezone.utc).isoformat()
            )
            tags = [
                tag.get("term", "").strip()
                for tag in (entry.get("tags") or [])
                if tag.get("term")
            ]

            signal = RawSignal(
                source=self.name,
                source_market="Overseas (Product Hunt)",
                title=title,
                description=summary[:800],
                url=link,
                score=0,  # Atom feed does not expose live vote counts
                comments_count=0,
                tags=tags,
                created_at=published,
                extra={
                    "feed_rank": idx + 1,
                    "fetch_mode": "atom_feed",
                },
            )
            unfiltered.append(signal)
            if not self.filter_ai_tools or _is_ai_or_tool(title, summary, tags):
                filtered.append(signal)

        chosen = filtered if filtered else unfiltered
        return chosen[: self.limit]


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    from config import load_settings

    cfg = load_settings()
    scraper = ProductHuntScraper(
        api_token=cfg.producthunt_api_token,
        limit=cfg.producthunt_limit,
    )
    data = scraper.fetch()
    print(f"Fetched {len(data)} Product Hunt items.")
    for row in data[:5]:
        print(f"- {row.title} (votes={row.score}): {row.url}")
