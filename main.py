"""Main CLI entrypoint for Cross-Market Radar daily pipeline.

Usage examples:
    python main.py                        # Full run across all 4 scrapers
    python main.py --skip-notify          # Run without sending webhooks
    python main.py --scrapers product_hunt,hacker_news,cn_signals
    python main.py --skip-scrape --date 2026-12-30  # Re-evaluate existing raw data
    python main.py --dry-run              # Offline pipeline check using rule prefilter + mock evaluator
"""

from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from analyzer.llm_evaluator import (
    ArbitrageOpportunity,
    DailyReportPayload,
    GatekeeperCriteria,
    LLMEvaluator,
    RejectedSignal,
    SignalScorecard,
    apply_rule_prefilter,
    deduplicate_raw_signals,
    load_gatekeeper_criteria,
)
from analyzer.report_generator import (
    save_daily_outputs,
    save_raw_signals,
    save_rejected_signals,
)
from config import Settings, load_settings
from notifier.webhook import dispatch_notifications
from scrapers.base import RawSignal
from scrapers.cn_signals import ChinaSignalsScraper
from scrapers.hacker_news import HackerNewsScraper
from scrapers.product_hunt import ProductHuntScraper
from scrapers.reddit_painpoints import RedditPainpointsScraper

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
)
logger = logging.getLogger("cross-market-radar")


def run_scrapers(settings: Settings, enabled: set[str]) -> list[RawSignal]:
    """Execute enabled modular scrapers and merge raw signals."""
    signals: list[RawSignal] = []

    if "product_hunt" in enabled:
        ph_scraper = ProductHuntScraper(
            api_token=settings.producthunt_api_token,
            limit=settings.producthunt_limit,
        )
        try:
            signals.extend(ph_scraper.fetch())
        except Exception as exc:  # noqa: BLE001
            logger.error("[Pipeline] Product Hunt scraper failed: %s", exc)

    if "hacker_news" in enabled:
        hn_scraper = HackerNewsScraper(
            keywords=settings.hn_keywords,
            min_points=settings.hn_min_points,
            limit_per_query=settings.hn_limit_per_query,
        )
        try:
            signals.extend(hn_scraper.fetch())
        except Exception as exc:  # noqa: BLE001
            logger.error("[Pipeline] Hacker News scraper failed: %s", exc)

    if "cn_signals" in enabled:
        cn_scraper = ChinaSignalsScraper(
            v2ex_nodes=settings.cn_v2ex_nodes,
            limit_per_source=settings.cn_limit_per_source,
        )
        try:
            signals.extend(cn_scraper.fetch())
        except Exception as exc:  # noqa: BLE001
            logger.error("[Pipeline] China signals scraper failed: %s", exc)

    if "reddit" in enabled:
        reddit_scraper = RedditPainpointsScraper(
            subreddits=settings.reddit_subreddits,
            keywords=settings.reddit_keywords,
            min_score=settings.reddit_min_score,
            limit_per_query=settings.reddit_limit_per_query,
            client_id=settings.reddit_client_id,
            client_secret=settings.reddit_client_secret,
            user_agent=settings.reddit_user_agent,
        )
        try:
            signals.extend(reddit_scraper.fetch())
        except Exception as exc:  # noqa: BLE001
            logger.error("[Pipeline] Reddit scraper failed: %s", exc)

    return signals


def load_raw_signals(raw_path: Path) -> list[RawSignal]:
    if not raw_path.exists():
        raise FileNotFoundError(f"Raw signal file not found: {raw_path}")
    payload = json.loads(raw_path.read_text(encoding="utf-8"))
    return [RawSignal.from_dict(item) for item in payload.get("signals", [])]


def build_dry_run_report(
    signals: list[RawSignal],
    report_date: str,
    criteria: GatekeeperCriteria | None = None,
) -> tuple[DailyReportPayload, list[RejectedSignal]]:
    """Create a schema-valid report & rejected log without hitting an external LLM API."""
    active_criteria = criteria or GatekeeperCriteria()
    deduped = deduplicate_raw_signals(signals)
    prefiltered, rule_rejected = apply_rule_prefilter(deduped, active_criteria)

    opportunities: list[ArbitrageOpportunity] = []
    for item in prefiltered[:5]:
        direction = (
            "中转外"
            if item.source in ("reddit_painpoints", "cn_signals", "hacker_news")
            else "外转中"
        )
        opportunities.append(
            ArbitrageOpportunity(
                project_name=item.title[:60] or "未命名商机",
                source_market=item.source_market,
                monetization_model="订阅",
                core_pain_point=item.description[:140] or item.title,
                arbitrage_direction=direction,
                mvp_difficulty=2,
                credit_pack_idea=(
                    "将原按月订阅改为按次/按量 Token 积分包（如 $9 / 100 积分永久有效），"
                    "降低尝鲜门槛并配合新用户免费体验额度提升转化。"
                ),
                scorecard=SignalScorecard(
                    pain_intensity=4,
                    wtp_score=4,
                    arbitrage_edge=4,
                    is_self_promotion=False,
                    verdict_reason="Dry-run 示例评分，填入 LLM_API_KEY 后将输出真实三维评估。",
                ),
                source_platform=item.source,
                source_url=item.url,
                signal_score=item.score,
                tags=item.tags[:4] or ["DryRun"],
                why_now="Dry-run 离线验证输出，填入 LLM_API_KEY 后将生成真实深度分析。",
            )
        )

    report = DailyReportPayload(
        date=report_date,
        generated_at=datetime.now(timezone.utc).isoformat(),
        model="dry-run-local",
        total_raw_signals=len(signals),
        total_rejected=len(rule_rejected),
        total_opportunities=len(opportunities),
        filter_stats={
            "dedup_dropped": len(signals) - len(deduped),
            "rule_prefilter_rejected": len(rule_rejected),
            "llm_gatekeeper_rejected": 0,
            "code_threshold_rejected": 0,
        },
        summary="本次为 --dry-run 本地连通性测试输出，用于验证规则预拦截、数据结构、报告生成与前端渲染。",
        opportunities=opportunities,
    )
    return report, rule_rejected


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Cross-Market Radar: 中外 AI 应用与微商机跨市场套利雷达"
    )
    parser.add_argument(
        "--date",
        default=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        help="Report date in YYYY-MM-DD format (default: today UTC).",
    )
    parser.add_argument(
        "--scrapers",
        default="product_hunt,hacker_news,cn_signals,reddit",
        help="Comma-separated scrapers to run: product_hunt,hacker_news,cn_signals,reddit",
    )
    parser.add_argument(
        "--skip-scrape",
        action="store_true",
        help="Skip live scraping and reuse data/raw/<date>.json.",
    )
    parser.add_argument(
        "--skip-notify",
        action="store_true",
        help="Skip sending webhook notifications even if configured.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Skip LLM API call & webhooks, generating schema-valid mock output from raw data.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    settings = load_settings()
    criteria = load_gatekeeper_criteria(settings.criteria_path)
    report_date: str = args.date
    raw_path = settings.raw_data_dir / f"{report_date}.json"

    logger.info("=== Cross-Market Radar starting for %s ===", report_date)

    # Step 1: Scrape or load cached raw signals
    if args.skip_scrape:
        logger.info("[Step 1/4] Loading cached raw signals from %s", raw_path)
        signals = load_raw_signals(raw_path)
    else:
        enabled = {s.strip().lower() for s in args.scrapers.split(",") if s.strip()}
        logger.info("[Step 1/4] Running scrapers: %s", ", ".join(sorted(enabled)))
        signals = run_scrapers(settings, enabled)
        saved_raw = save_raw_signals(signals, report_date, settings.raw_data_dir)
        logger.info("[Step 1/4] Saved %d raw signals to %s", len(signals), saved_raw)

    # Step 2: Deduplicate, gatekeep & evaluate with LLM (or dry-run)
    if args.dry_run:
        logger.info("[Step 2/4] Running in --dry-run mode (no LLM API call).")
        report, rejected = build_dry_run_report(signals, report_date, criteria=criteria)
    else:
        logger.info(
            "[Step 2/4] Gatekeeping & evaluating %d raw signals with %s (%s)...",
            len(signals),
            settings.llm_model,
            settings.llm_base_url,
        )
        evaluator = LLMEvaluator(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            timeout_seconds=settings.llm_timeout_seconds,
            max_opportunities=settings.llm_max_opportunities,
            criteria=criteria,
        )
        report, rejected = evaluator.evaluate(signals, report_date=report_date)

    # Step 3: Save JSON, Markdown, latest.json, index.json, and rejected audit log
    json_path, md_path, latest_path, index_path = save_daily_outputs(
        report, settings.data_dir
    )
    rejected_path = save_rejected_signals(
        rejected, report_date, settings.rejected_data_dir
    )
    logger.info(
        "[Step 3/4] Outputs written:\n  - %s\n  - %s\n  - %s\n  - %s\n  - %s (%d rejected)",
        json_path,
        md_path,
        latest_path,
        index_path,
        rejected_path,
        len(rejected),
    )

    # Step 4: Webhook notifications
    if args.skip_notify or args.dry_run:
        logger.info("[Step 4/4] Notifications skipped.")
    else:
        sent = dispatch_notifications(settings, report)
        logger.info("[Step 4/4] Notifications dispatched: %s", sent or "none")

    logger.info(
        "=== Done! Generated %d opportunities (blocked %d noise signals) for %s ===",
        report.total_opportunities,
        report.total_rejected,
        report_date,
    )


if __name__ == "__main__":
    main()
