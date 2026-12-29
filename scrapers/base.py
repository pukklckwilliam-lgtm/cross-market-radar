"""Shared scraper abstractions, data models, and resilient HTTP helpers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


@dataclass
class RawSignal:
    """Normalized item emitted by any scraper before LLM evaluation."""

    source: str  # e.g. "product_hunt", "reddit"
    source_market: str  # e.g. "US / Global", "CN"
    title: str
    description: str
    url: str
    score: int = 0  # upvotes / votesCount
    comments_count: int = 0
    tags: list[str] = field(default_factory=list)
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> RawSignal:
        return cls(
            source=str(payload.get("source", "unknown")),
            source_market=str(payload.get("source_market", "Global")),
            title=str(payload.get("title", "")),
            description=str(payload.get("description", "")),
            url=str(payload.get("url", "")),
            score=int(payload.get("score", 0) or 0),
            comments_count=int(payload.get("comments_count", 0) or 0),
            tags=[str(t) for t in (payload.get("tags") or [])],
            created_at=str(
                payload.get("created_at") or datetime.now(timezone.utc).isoformat()
            ),
            extra=dict(payload.get("extra") or {}),
        )


def build_http_session(user_agent: str | None = None) -> requests.Session:
    """Create a requests.Session with exponential retry for transient HTTP errors."""
    session = requests.Session()
    retry = Retry(
        total=3,
        backoff_factor=1.2,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET", "POST"),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(
        {
            "User-Agent": user_agent
            or "Mozilla/5.0 (compatible; CrossMarketRadar/0.1; +https://github.com/cross-market-radar)"
        }
    )
    return session


class BaseScraper(ABC):
    """Base interface that every data source scraper implements."""

    name: str = "base"

    @abstractmethod
    def fetch(self) -> list[RawSignal]:
        """Fetch raw market signals from this source."""
