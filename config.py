"""Centralized configuration loader for cross-market-radar."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _parse_csv_env(name: str, default: list[str]) -> list[str]:
    raw = os.getenv(name, "").strip()
    if not raw:
        return list(default)
    return [item.strip() for item in raw.split(",") if item.strip()]


def _parse_int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """Application settings sourced exclusively from environment variables."""

    # Paths
    base_dir: Path = BASE_DIR
    data_dir: Path = field(default_factory=lambda: BASE_DIR / "data")
    raw_data_dir: Path = field(default_factory=lambda: BASE_DIR / "data" / "raw")
    rejected_data_dir: Path = field(default_factory=lambda: BASE_DIR / "data" / "rejected")
    criteria_path: Path = field(default_factory=lambda: BASE_DIR / "criteria.yaml")

    # LLM (OpenAI-compatible)
    llm_api_key: str = field(default_factory=lambda: os.getenv("LLM_API_KEY", "").strip())
    llm_base_url: str = field(
        default_factory=lambda: os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").strip()
    )
    llm_model: str = field(default_factory=lambda: os.getenv("LLM_MODEL", "gpt-4o-mini").strip())
    llm_timeout_seconds: int = field(
        default_factory=lambda: _parse_int_env("LLM_TIMEOUT_SECONDS", 90)
    )
    llm_max_opportunities: int = field(
        default_factory=lambda: _parse_int_env("LLM_MAX_OPPORTUNITIES", 15)
    )

    # Product Hunt (overseas supply)
    producthunt_api_token: str = field(
        default_factory=lambda: os.getenv("PRODUCTHUNT_API_TOKEN", "").strip()
    )
    producthunt_limit: int = field(
        default_factory=lambda: _parse_int_env("PRODUCTHUNT_LIMIT", 20)
    )

    # Hacker News (overseas demand + Show HN, zero-key)
    hn_keywords: list[str] = field(
        default_factory=lambda: _parse_csv_env(
            "HN_KEYWORDS",
            ["alternative", "too expensive", "is there a tool", "looking for an app"],
        )
    )
    hn_min_points: int = field(default_factory=lambda: _parse_int_env("HN_MIN_POINTS", 15))
    hn_limit_per_query: int = field(
        default_factory=lambda: _parse_int_env("HN_LIMIT_PER_QUERY", 8)
    )

    # China-native signals (V2EX create/ideas + SSPAI, zero-key -> 中转外)
    cn_v2ex_nodes: list[str] = field(
        default_factory=lambda: _parse_csv_env("CN_V2EX_NODES", ["create", "ideas"])
    )
    cn_limit_per_source: int = field(
        default_factory=lambda: _parse_int_env("CN_LIMIT_PER_SOURCE", 12)
    )

    # Reddit (overseas demand; OAuth recommended in GitHub Actions)
    reddit_client_id: str = field(
        default_factory=lambda: os.getenv("REDDIT_CLIENT_ID", "").strip()
    )
    reddit_client_secret: str = field(
        default_factory=lambda: os.getenv("REDDIT_CLIENT_SECRET", "").strip()
    )
    reddit_user_agent: str = field(
        default_factory=lambda: os.getenv(
            "REDDIT_USER_AGENT",
            "cross-market-radar/0.1 (+https://github.com/cross-market-radar)",
        ).strip()
    )
    reddit_subreddits: list[str] = field(
        default_factory=lambda: _parse_csv_env(
            "REDDIT_SUBREDDITS", ["SaaS", "Entrepreneur", "apps"]
        )
    )
    reddit_keywords: list[str] = field(
        default_factory=lambda: _parse_csv_env(
            "REDDIT_KEYWORDS", ["alternative", "too expensive", "is there an app"]
        )
    )
    reddit_min_score: int = field(default_factory=lambda: _parse_int_env("REDDIT_MIN_SCORE", 10))
    reddit_limit_per_query: int = field(
        default_factory=lambda: _parse_int_env("REDDIT_LIMIT_PER_QUERY", 10)
    )

    # Webhooks
    feishu_webhook_url: str = field(
        default_factory=lambda: os.getenv("FEISHU_WEBHOOK_URL", "").strip()
    )
    feishu_webhook_secret: str = field(
        default_factory=lambda: os.getenv("FEISHU_WEBHOOK_SECRET", "").strip()
    )
    discord_webhook_url: str = field(
        default_factory=lambda: os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    )
    telegram_bot_token: str = field(
        default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    )
    telegram_chat_id: str = field(
        default_factory=lambda: os.getenv("TELEGRAM_CHAT_ID", "").strip()
    )
    dashboard_url: str = field(default_factory=lambda: os.getenv("DASHBOARD_URL", "").strip())


def load_settings() -> Settings:
    """Return a freshly loaded Settings instance."""
    return Settings()
