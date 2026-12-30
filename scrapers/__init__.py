"""Modular data scrapers for Cross-Market Radar."""

from scrapers.base import BaseScraper, RawSignal
from scrapers.cn_signals import ChinaSignalsScraper
from scrapers.hacker_news import HackerNewsScraper
from scrapers.product_hunt import ProductHuntScraper
from scrapers.reddit_painpoints import RedditPainpointsScraper

__all__ = [
    "BaseScraper",
    "RawSignal",
    "ProductHuntScraper",
    "RedditPainpointsScraper",
    "HackerNewsScraper",
    "ChinaSignalsScraper",
]
