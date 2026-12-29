"""Reddit pain-point scraper for high-signal complaint & alternative-seeking posts.

Targets configurable subreddits (default: r/SaaS, r/Entrepreneur, r/apps) for posts
matching pain-point queries such as "alternative", "too expensive", and
"is there an app".

Supports three resilience tiers:
1. Official Reddit OAuth API (when ``REDDIT_CLIENT_ID`` & ``REDDIT_CLIENT_SECRET`` are set)
   — recommended for GitHub Actions to avoid shared-IP rate limiting.
2. Public Reddit Search JSON endpoint (zero API keys required).
3. Public Reddit Search RSS feed fallback if JSON search is rate-limited.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timezone
from html import unescape
from typing import Any

import feedparser

from scrapers.base import BaseScraper, RawSignal, build_http_session

logger = logging.getLogger(__name__)

REDDIT_TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
REDDIT_OAUTH_BASE = "https://oauth.reddit.com"
REDDIT_PUBLIC_BASE = "https://www.reddit.com"


def _clean_text(text: str) -> str:
    cleaned = re.sub(r"<[^>]+>", " ", text or "")
    cleaned = unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


class RedditPainpointsScraper(BaseScraper):
    """Fetches high-upvoted user pain-point posts from target subreddits."""

    name = "reddit_painpoints"

    def __init__(
        self,
        subreddits: list[str] | None = None,
        keywords: list[str] | None = None,
        min_score: int = 10,
        limit_per_query: int = 10,
        time_filter: str = "week",
        client_id: str = "",
        client_secret: str = "",
        user_agent: str = "cross-market-radar/0.1 (+https://github.com/cross-market-radar)",
    ) -> None:
        self.subreddits = subreddits or ["SaaS", "Entrepreneur", "apps"]
        self.keywords = keywords or ["alternative", "too expensive", "is there an app"]
        self.min_score = max(0, min_score)
        self.limit_per_query = max(1, limit_per_query)
        self.time_filter = time_filter
        self.client_id = client_id.strip()
        self.client_secret = client_secret.strip()
        self.session = build_http_session(user_agent=user_agent)
        self._oauth_token: str | None = None

    def fetch(self) -> list[RawSignal]:
        if self.client_id and self.client_secret:
            self._authenticate_oauth()

        seen_urls: set[str] = set()
        collected: list[RawSignal] = []

        for subreddit in self.subreddits:
            for keyword in self.keywords:
                try:
                    posts = self._search_subreddit(subreddit, keyword)
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "[Reddit] Failed querying r/%s for '%s': %s",
                        subreddit,
                        keyword,
                        exc,
                    )
                    continue

                for post in posts:
                    if post.url in seen_urls:
                        continue
                    seen_urls.add(post.url)
                    collected.append(post)

                # Polite pacing to stay well inside Reddit rate limits
                time.sleep(0.6)

        collected.sort(key=lambda item: (item.score, item.comments_count), reverse=True)
        logger.info(
            "[Reddit] Collected %d unique pain-point posts across %d subreddits.",
            len(collected),
            len(self.subreddits),
        )
        return collected

    def _authenticate_oauth(self) -> None:
        try:
            response = self.session.post(
                REDDIT_TOKEN_URL,
                auth=(self.client_id, self.client_secret),
                data={"grant_type": "client_credentials"},
                timeout=15,
            )
            response.raise_for_status()
            token = response.json().get("access_token")
            if token:
                self._oauth_token = token
                logger.info("[Reddit] Authenticated via OAuth client_credentials.")
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "[Reddit] OAuth token fetch failed (%s); falling back to public endpoints.",
                exc,
            )
            self._oauth_token = None

    def _search_subreddit(self, subreddit: str, keyword: str) -> list[RawSignal]:
        query = f'"{keyword}"' if " " in keyword else keyword
        params = {
            "q": query,
            "restrict_sr": "1",
            "sort": "top",
            "t": self.time_filter,
            "limit": str(self.limit_per_query),
        }

        if self._oauth_token:
            url = f"{REDDIT_OAUTH_BASE}/r/{subreddit}/search"
            headers = {"Authorization": f"Bearer {self._oauth_token}"}
            resp = self.session.get(url, params=params, headers=headers, timeout=20)
            if resp.status_code == 200:
                return self._parse_json_listing(resp.json(), subreddit, keyword, "oauth")
            logger.warning(
                "[Reddit] OAuth search r/%s returned HTTP %s; trying public JSON.",
                subreddit,
                resp.status_code,
            )

        # Tier 2: Public JSON endpoint
        public_url = f"{REDDIT_PUBLIC_BASE}/r/{subreddit}/search.json"
        resp = self.session.get(public_url, params=params, timeout=20)
        if resp.status_code == 200:
            return self._parse_json_listing(resp.json(), subreddit, keyword, "public_json")

        # Tier 3: Public RSS fallback (often succeeds even when .json returns 403/429)
        logger.warning(
            "[Reddit] Public JSON r/%s returned HTTP %s; falling back to RSS.",
            subreddit,
            resp.status_code,
        )
        rss_url = f"{REDDIT_PUBLIC_BASE}/r/{subreddit}/search.rss"
        rss_resp = self.session.get(rss_url, params=params, timeout=20)
        rss_resp.raise_for_status()
        return self._parse_rss_listing(rss_resp.text, subreddit, keyword)

    def _parse_json_listing(
        self,
        payload: dict[str, Any],
        subreddit: str,
        keyword: str,
        fetch_mode: str,
    ) -> list[RawSignal]:
        children = payload.get("data", {}).get("children", [])
        results: list[RawSignal] = []

        for child in children:
            post = child.get("data") or {}
            score = int(post.get("score") or 0)
            if score < self.min_score:
                continue

            title = (post.get("title") or "").strip()
            selftext = _clean_text(post.get("selftext") or "")
            permalink = post.get("permalink") or ""
            url = (
                f"https://www.reddit.com{permalink}"
                if permalink.startswith("/")
                else (post.get("url") or "")
            )
            created_utc = post.get("created_utc")
            created_iso = (
                datetime.fromtimestamp(float(created_utc), tz=timezone.utc).isoformat()
                if created_utc
                else datetime.now(timezone.utc).isoformat()
            )
            flair = (post.get("link_flair_text") or "").strip()
            tags = [f"r/{subreddit}", keyword]
            if flair:
                tags.append(flair)

            results.append(
                RawSignal(
                    source=self.name,
                    source_market=f"Overseas (Reddit r/{subreddit})",
                    title=title,
                    description=(selftext or title)[:1000],
                    url=url,
                    score=score,
                    comments_count=int(post.get("num_comments") or 0),
                    tags=tags,
                    created_at=created_iso,
                    extra={
                        "subreddit": subreddit,
                        "matched_keyword": keyword,
                        "author": post.get("author") or "",
                        "fetch_mode": fetch_mode,
                    },
                )
            )

        return results

    def _parse_rss_listing(
        self, xml_text: str, subreddit: str, keyword: str
    ) -> list[RawSignal]:
        parsed = feedparser.parse(xml_text)
        results: list[RawSignal] = []

        for entry in parsed.entries[: self.limit_per_query]:
            title = (entry.get("title") or "").strip()
            summary = _clean_text(entry.get("summary") or "")
            link = (entry.get("link") or "").strip()
            updated = (
                entry.get("updated")
                or entry.get("published")
                or datetime.now(timezone.utc).isoformat()
            )

            results.append(
                RawSignal(
                    source=self.name,
                    source_market=f"Overseas (Reddit r/{subreddit})",
                    title=title,
                    description=(summary or title)[:1000],
                    url=link,
                    score=0,  # RSS feed does not expose vote score
                    comments_count=0,
                    tags=[f"r/{subreddit}", keyword],
                    created_at=updated,
                    extra={
                        "subreddit": subreddit,
                        "matched_keyword": keyword,
                        "fetch_mode": "rss_fallback",
                    },
                )
            )

        return results


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    from config import load_settings

    cfg = load_settings()
    scraper = RedditPainpointsScraper(
        subreddits=cfg.reddit_subreddits,
        keywords=cfg.reddit_keywords,
        min_score=cfg.reddit_min_score,
        limit_per_query=cfg.reddit_limit_per_query,
        client_id=cfg.reddit_client_id,
        client_secret=cfg.reddit_client_secret,
        user_agent=cfg.reddit_user_agent,
    )
    posts = scraper.fetch()
    print(f"Fetched {len(posts)} Reddit pain-point posts.")
    for item in posts[:5]:
        print(f"- [{item.score}] {item.title} ({item.url})")
