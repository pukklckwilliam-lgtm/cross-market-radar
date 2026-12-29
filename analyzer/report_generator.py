"""Persistence and human-readable Markdown report generation for daily radar runs."""

from __future__ import annotations

import json
import re
from pathlib import Path

from analyzer.llm_evaluator import DailyReportPayload
from scrapers.base import RawSignal

DATE_JSON_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}\.json$")


def _difficulty_stars(level: int) -> str:
    clamped = max(1, min(5, level))
    return "★" * clamped + "☆" * (5 - clamped)


def generate_markdown_report(report: DailyReportPayload) -> str:
    """Render a clean, readable Markdown daily arbitrage report."""
    lines: list[str] = [
        f"# 📡 Cross-Market Radar 每日套利雷达 ({report.date})",
        "",
        f"> 生成时间：`{report.generated_at}` | 评估模型：`{report.model}` | "
        f"原始信号：`{report.total_raw_signals}` 条 | 精选商机：`{report.total_opportunities}` 条",
        "",
    ]

    if report.summary:
        lines.extend(
            [
                "## 🧭 今日趋势总览",
                "",
                report.summary,
                "",
            ]
        )

    if not report.opportunities:
        lines.extend(["今日暂无筛选出的高价值套利商机。", ""])
        return "\n".join(lines)

    # Quick summary table
    lines.extend(
        [
            "## 📊 商机速览表",
            "",
            "| # | 项目 / 商机 | 套利方向 | 变现模式 | MVP 难度 | 来源市场 |",
            "| :-: | :--- | :-: | :-: | :-: | :--- |",
        ]
    )
    for idx, opp in enumerate(report.opportunities, start=1):
        lines.append(
            f"| {idx} | **{opp.project_name}** | `{opp.arbitrage_direction}` | "
            f"`{opp.monetization_model}` | {opp.mvp_difficulty}/5 ({_difficulty_stars(opp.mvp_difficulty)}) | "
            f"{opp.source_market} |"
        )
    lines.append("")

    # Detailed cards
    lines.extend(["## 🔍 商机深度拆解", ""])
    for idx, opp in enumerate(report.opportunities, start=1):
        tag_str = " ".join(f"`#{t}`" for t in opp.tags) if opp.tags else ""
        lines.extend(
            [
                f"### {idx}. {opp.project_name}",
                "",
                f"- **套利方向**：`{opp.arbitrage_direction}`　｜　**变现模式**：`{opp.monetization_model}`　｜　"
                f"**MVP 难度**：`{opp.mvp_difficulty}/5` ({_difficulty_stars(opp.mvp_difficulty)})",
                f"- **来源市场**：{opp.source_market}"
                + (f"（热度：{opp.signal_score}）" if opp.signal_score else ""),
            ]
        )
        if opp.source_url:
            lines.append(f"- **原始链接**：{opp.source_url}")
        if tag_str:
            lines.append(f"- **标签**：{tag_str}")
        if opp.why_now:
            lines.append(f"- **信息差亮点**：{opp.why_now}")
        lines.extend(
            [
                "",
                f"**核心痛点**：{opp.core_pain_point}",
                "",
                f"**Token 积分包改造建议**：{opp.credit_pack_idea}",
                "",
                "---",
                "",
            ]
        )

    return "\n".join(lines)


def save_raw_signals(
    signals: list[RawSignal], report_date: str, raw_dir: Path
) -> Path:
    """Persist scraped raw items under data/raw/YYYY-MM-DD.json."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_path = raw_dir / f"{report_date}.json"
    payload = {
        "date": report_date,
        "count": len(signals),
        "signals": [item.to_dict() for item in signals],
    }
    raw_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return raw_path


def save_daily_outputs(
    report: DailyReportPayload, data_dir: Path
) -> tuple[Path, Path, Path, Path]:
    """Write YYYY-MM-DD.json, YYYY-MM-DD.md, latest.json, and index.json."""
    data_dir.mkdir(parents=True, exist_ok=True)

    json_path = data_dir / f"{report.date}.json"
    md_path = data_dir / f"{report.date}.md"
    latest_path = data_dir / "latest.json"
    index_path = data_dir / "index.json"

    serialized = json.dumps(report.model_dump(), ensure_ascii=False, indent=2)
    json_path.write_text(serialized, encoding="utf-8")
    latest_path.write_text(serialized, encoding="utf-8")

    markdown_body = generate_markdown_report(report)
    md_path.write_text(markdown_body, encoding="utf-8")

    # Rebuild manifest of all available daily JSON reports (newest first)
    available_dates = sorted(
        (
            file.stem
            for file in data_dir.iterdir()
            if file.is_file() and DATE_JSON_PATTERN.match(file.name)
        ),
        reverse=True,
    )
    manifest = {
        "latest": available_dates[0] if available_dates else report.date,
        "dates": available_dates,
    }
    index_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    return json_path, md_path, latest_path, index_path
