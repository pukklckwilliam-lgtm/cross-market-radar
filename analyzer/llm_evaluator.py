"""OpenAI-compatible LLM deduplication, source-aware gatekeeper, & arbitrage evaluator.

Implements a 3-layer signal-vs-noise architecture:
1. Deterministic rule pre-filter & deduplication (zero tokens): drops duplicate URLs/titles,
   obvious Reddit self-promotion posts, and hiring/megathread noise.
2. Source-aware LLM evaluation with explicit veto rules & few-shot examples from criteria.yaml:
   distinguishes overseas supply (Product Hunt / Show HN), overseas demand complaints
   (Reddit / Ask HN), and China-native indie signals (V2EX / SSPAI). Scores every candidate on
   pain_intensity (1-5), wtp_score (1-5), arbitrage_edge (1-5), and flags self-promotion.
   Explicitly permits returning an empty list (never pads).
3. Code-enforced hard threshold cutoff: Python enforces thresholds from criteria.yaml
   (min per-dimension scores, min total score, max MVP difficulty, self-promo veto) and
   records every blocked item into a rejected audit trail for continuous tuning.
"""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import yaml
from openai import OpenAI
from pydantic import BaseModel, Field, field_validator, model_validator

from scrapers.base import RawSignal

logger = logging.getLogger(__name__)


@dataclass
class GatekeeperCriteria:
    """Runtime criteria loaded from criteria.yaml (with safe built-in defaults)."""

    reject_self_promotion: bool = True
    min_pain_intensity: int = 3
    min_wtp_score: int = 3
    min_arbitrage_edge: int = 3
    min_total_score: int = 10
    max_mvp_difficulty: int = 4

    reddit_self_promo_patterns: list[str] = field(
        default_factory=lambda: [
            r"\bi built\b",
            r"\bwe built\b",
            r"\bi made an? (app|tool|saas|platform)\b",
            r"\bjust launched\b",
            r"\bcheck out (my|our)\b",
            r"\broast my (landing page|saas|app|startup)\b",
            r"\blooking for beta testers\b",
        ]
    )
    global_noise_patterns: list[str] = field(
        default_factory=lambda: [
            r"\[hiring\]",
            r"\bfor hire\b",
            r"\bweekly (self-?promotion|thread|megathread)\b",
            r"招聘|内推|求职|捞人|出二手|拼车|合租",
        ]
    )
    source_rubrics: dict[str, dict[str, str]] = field(default_factory=dict)
    hard_reject_rules: list[str] = field(
        default_factory=lambda: [
            "软广与自推帖（仅限需求吐槽源）：Reddit/Ask HN 帖子明显在推销自己开发的产品或贴导流链接。",
            "大厂开源与重基础设施：大厂底层模型、重型自托管 OS、重双边网络效应项目。",
            "无付费价值的纯白嫖/玩具：只找 100% 免费基础工具或个人练手 Demo。",
            "行业新闻与宏大水帖：融资新闻、趋势感慨、创业鸡汤、纯硬件种草。",
            "无法跨市场迁移的强地域绑定工具：强绑定中国本土封闭生态或单一地区法规。",
            "无差异化红海套壳：普通 ChatGPT 聊天套壳或通用提示词合集。",
        ]
    )
    few_shot_keep: list[dict[str, str]] = field(default_factory=list)
    few_shot_reject: list[dict[str, str]] = field(default_factory=list)


def load_gatekeeper_criteria(criteria_path: Path | None = None) -> GatekeeperCriteria:
    """Load gatekeeper thresholds, pre-filter patterns, source rubrics, and few-shot rules."""
    defaults = GatekeeperCriteria()
    if not criteria_path or not criteria_path.exists():
        return defaults

    try:
        raw = yaml.safe_load(criteria_path.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001
        logger.warning("[Gatekeeper] Failed to parse %s (%s); using defaults.", criteria_path, exc)
        return defaults

    thresholds = raw.get("thresholds") or {}
    pre_filter = raw.get("pre_filter") or {}
    few_shot = raw.get("few_shot_examples") or {}

    return GatekeeperCriteria(
        reject_self_promotion=bool(
            thresholds.get("reject_self_promotion", defaults.reject_self_promotion)
        ),
        min_pain_intensity=int(
            thresholds.get("min_pain_intensity", defaults.min_pain_intensity)
        ),
        min_wtp_score=int(thresholds.get("min_wtp_score", defaults.min_wtp_score)),
        min_arbitrage_edge=int(
            thresholds.get("min_arbitrage_edge", defaults.min_arbitrage_edge)
        ),
        min_total_score=int(thresholds.get("min_total_score", defaults.min_total_score)),
        max_mvp_difficulty=int(
            thresholds.get("max_mvp_difficulty", defaults.max_mvp_difficulty)
        ),
        reddit_self_promo_patterns=list(
            pre_filter.get("reddit_self_promo_patterns")
            or defaults.reddit_self_promo_patterns
        ),
        global_noise_patterns=list(
            pre_filter.get("global_noise_patterns") or defaults.global_noise_patterns
        ),
        source_rubrics=dict(raw.get("source_rubrics") or {}),
        hard_reject_rules=list(raw.get("hard_reject_rules") or defaults.hard_reject_rules),
        few_shot_keep=list(few_shot.get("keep") or []),
        few_shot_reject=list(few_shot.get("reject") or []),
    )


class SignalScorecard(BaseModel):
    """Multi-dimensional quality scorecard used for deterministic code-level cutoffs."""

    pain_intensity: int = Field(..., ge=1, le=5, description="痛点烈度 (1-5)")
    wtp_score: int = Field(..., ge=1, le=5, description="商业付费潜力与证据 (1-5)")
    arbitrage_edge: int = Field(..., ge=1, le=5, description="中外跨市场信息差 (1-5)")
    total_score: int = Field(default=0, ge=3, le=15, description="三项总分 (3-15)")
    is_self_promotion: bool = Field(default=False, description="是否疑似软广/自推帖")
    verdict_reason: str = Field(default="", description="评分或拦截依据")

    @field_validator("pain_intensity", "wtp_score", "arbitrage_edge", mode="before")
    @classmethod
    def _clamp_1_5(cls, value: Any) -> int:
        try:
            num = int(round(float(value)))
        except (TypeError, ValueError):
            num = 1
        return max(1, min(5, num))

    @model_validator(mode="after")
    def _compute_total(self) -> SignalScorecard:
        self.total_score = self.pain_intensity + self.wtp_score + self.arbitrage_edge
        return self


class ArbitrageOpportunity(BaseModel):
    """Strict output schema for a single cross-market arbitrage opportunity."""

    project_name: str = Field(..., min_length=1, description="项目或商机名称")
    source_market: str = Field(
        ..., min_length=1, description="原始来源市场，如 海外 Product Hunt / 海外 Hacker News / 中国 V2EX 分享创造"
    )
    monetization_model: Literal["订阅", "积分包"] = Field(
        ..., description="原始或最适配的变现模式：订阅 或 积分包"
    )
    core_pain_point: str = Field(..., min_length=1, description="核心用户痛点与未满足需求")
    arbitrage_direction: Literal["中转外", "外转中"] = Field(
        ..., description="套利方向：中转外 或 外转中"
    )
    mvp_difficulty: int = Field(
        ..., ge=1, le=5, description="独立开发者 MVP 复刻难度（1=最简单，5=最难）"
    )
    credit_pack_idea: str = Field(
        ..., min_length=1, description="如何改造成按量付费 / Token 积分包变现的具体建议"
    )

    # Quality gatekeeper scorecard & auxiliary metadata
    scorecard: SignalScorecard | None = Field(
        default=None, description="3维质量打分与防噪音校验结果"
    )
    source_platform: str = Field(default="unknown", description="采集平台标识")
    source_url: str = Field(default="", description="原始链接")
    signal_score: int = Field(default=0, ge=0, description="原始票数/点赞数/回复数")
    tags: list[str] = Field(default_factory=list, description="关键词标签")
    why_now: str = Field(default="", description="一句话跨市场信息差/套利逻辑")

    @field_validator("monetization_model", mode="before")
    @classmethod
    def _normalize_monetization(cls, value: Any) -> str:
        text = str(value or "").strip().lower()
        if any(
            token in text
            for token in ("积分", "credit", "token", "payg", "按量", "按次", "一次性")
        ):
            return "积分包"
        return "订阅"

    @field_validator("arbitrage_direction", mode="before")
    @classmethod
    def _normalize_direction(cls, value: Any) -> str:
        text = str(value or "").strip().lower()
        if any(
            token in text
            for token in ("中转外", "出海", "cn2global", "cn->global", "china to")
        ):
            return "中转外"
        return "外转中"

    @field_validator("mvp_difficulty", mode="before")
    @classmethod
    def _normalize_difficulty(cls, value: Any) -> int:
        try:
            num = int(round(float(value)))
        except (TypeError, ValueError):
            num = 3
        return max(1, min(5, num))

    @field_validator("tags", mode="before")
    @classmethod
    def _normalize_tags(cls, value: Any) -> list[str]:
        if isinstance(value, str):
            return [t.strip() for t in value.split(",") if t.strip()][:5]
        if isinstance(value, list):
            return [str(t).strip() for t in value if str(t).strip()][:5]
        return []


class RejectedSignal(BaseModel):
    """Audit record for a signal filtered out as noise."""

    title: str
    source_platform: str = "unknown"
    source_market: str = ""
    source_url: str = ""
    signal_score: int = 0
    stage: Literal["rule_prefilter", "llm_gatekeeper", "code_threshold"]
    reject_reason: str
    is_self_promotion: bool = False
    scorecard: SignalScorecard | None = None


class DailyReportPayload(BaseModel):
    """Top-level daily JSON file saved under data/YYYY-MM-DD.json."""

    date: str
    generated_at: str
    model: str
    total_raw_signals: int
    total_rejected: int = 0
    total_opportunities: int
    filter_stats: dict[str, int] = Field(default_factory=dict)
    summary: str = ""
    opportunities: list[ArbitrageOpportunity] = Field(default_factory=list)


def classify_signal_bucket(signal: RawSignal) -> str:
    """Tag each signal with its commercial role for source-aware LLM evaluation."""
    if signal.source == "cn_signals":
        return "china_native"
    if signal.source == "product_hunt":
        return "overseas_supply"
    if signal.source == "hacker_news" and signal.extra.get("kind") == "show_hn":
        return "overseas_supply"
    return "overseas_demand"


def balance_signals_across_sources(
    signals: list[RawSignal], max_total: int = 45
) -> list[RawSignal]:
    """Round-robin interleave across signal sources so no single feed crowds out others."""
    buckets: dict[str, list[RawSignal]] = defaultdict(list)
    for item in signals:
        buckets[item.source].append(item)

    ordered_keys = sorted(buckets.keys())
    selected: list[RawSignal] = []
    idx = 0
    while len(selected) < max_total:
        added_in_round = False
        for key in ordered_keys:
            if idx < len(buckets[key]):
                selected.append(buckets[key][idx])
                added_in_round = True
                if len(selected) >= max_total:
                    break
        if not added_in_round:
            break
        idx += 1

    return selected


def build_system_prompt(criteria: GatekeeperCriteria) -> str:
    """Dynamically construct the source-aware gatekeeper + evaluator prompt from criteria.yaml."""
    veto_bullets = "\n".join(f"  - {rule}" for rule in criteria.hard_reject_rules)

    rubric_lines = []
    for key, info in criteria.source_rubrics.items():
        label = info.get("label", key)
        guidance = str(info.get("guidance", "")).strip()
        rubric_lines.append(f"  - 【{label} (`signal_type={key}`)】：{guidance}")
    rubric_section = (
        "\n【分源评估尺子（极其重要，请按每条信号的 signal_type 分别采用对应标准）】\n"
        + "\n".join(rubric_lines)
        + "\n"
        if rubric_lines
        else ""
    )

    keep_block = ""
    if criteria.few_shot_keep:
        lines = []
        for idx, ex in enumerate(criteria.few_shot_keep, start=1):
            lines.append(
                f"  [正例 {idx}] 信号: {ex.get('signal', '')}\n"
                f"           判定: {ex.get('verdict', '')} | 原因: {ex.get('why', '')}"
            )
        keep_block = "\n".join(lines)

    reject_block = ""
    if criteria.few_shot_reject:
        lines = []
        for idx, ex in enumerate(criteria.few_shot_reject, start=1):
            lines.append(
                f"  [反例 {idx}] 信号: {ex.get('signal', '')}\n"
                f"           判定: {ex.get('verdict', '')} | 原因: {ex.get('why', '')}"
            )
        reject_block = "\n".join(lines)

    few_shot_section = ""
    if keep_block or reject_block:
        few_shot_section = (
            "\n参考正反例（请严格对齐以下筛选尺度）：\n"
            f"{keep_block}\n{reject_block}\n"
        )

    return f"""你是一位严格且懂实战的「中外 AI 应用与微商机跨市场套利」守门人兼独立产品顾问。

你的核心职责有两步：
【第一步：分源去噪与一票否决（Gatekeeper）】
对输入的原始信号进行语义合并去重，并剔除真正无商业价值的噪音。**如果没有合格商机，允许返回空的 "opportunities": []，绝不硬凑水帖；但对真正具备垂直商业场景与跨市场套利潜力的产品/痛点，也不要误杀！**
{rubric_section}
命中以下任意一条必须直接归入 rejected 数组：
{veto_bullets}

【第二步：3 维量化打分 + 深度拆解】
对每条通过一票否决的候选信号，结合其 `signal_type` 客观给出 1~5 分的三维打分：
- pain_intensity (1-5)：痛点/需求刚需度。1-2=伪需求或泛泛而谈；3=清晰垂直不便；4-5=高频刚需/直接省钱省时或创作者/B2B 强效率工具。
- wtp_score (1-5)：商业付费潜力与证据。
  * 对 `overseas_demand`（吐槽源）：看是否提及付费竞品、具体价格或明确换平替意愿；
  * 对 `overseas_supply` / `china_native`（产品供给源）：看该细分品类本身是否具备清晰商业付费模型（B2B/创作者/跨境/办公效率品类即使一句简介未写价格，也可客观评 3-5 分！）。
- arbitrage_edge (1-5)：中外跨市场信息差。1-2=两边都已卷成红海；3=有本地化/微支付/体验差；4-5=存在显著定价差、1:7 汇率差或国内低成本 AI 算力套利空间。
- is_self_promotion (true/false)：仅用于识别 Reddit/Ask HN 伪装成求助帖的自推软广；Product Hunt / Show HN / V2EX 分享创造 / 少数派属于合法供给源，正常为 false。

只有三项均 >= {criteria.min_pain_intensity}/{criteria.min_wtp_score}/{criteria.min_arbitrage_edge} 且总分 >= {criteria.min_total_score}/15、MVP 难度 <= {criteria.max_mvp_difficulty} 的商机才应放入 opportunities；其余放入 rejected 并说明一句话 reject_reason。
{few_shot_section}
输出语言：全部使用简体中文（专有名词可保留英文）。
严格输出一个合法 JSON 对象，不要输出任何额外说明或 Markdown 代码块：
{{
  "summary": "用 2-3 句话概括本批信号中真正有价值的「外转中 / 中转外」套利机会；若无合格商机请如实说明",
  "opportunities": [
    {{
      "project_name": "项目或商机名称",
      "source_market": "原始来源市场，例如：海外 Product Hunt / 海外 Hacker News / 中国 V2EX 分享创造",
      "monetization_model": "订阅 或 积分包（只能二选一）",
      "core_pain_point": "核心痛点与用户需求（60~140字）",
      "arbitrage_direction": "外转中 或 中转外（只能二选一）",
      "mvp_difficulty": 2,
      "credit_pack_idea": "具体的 Token 积分包改造与定价建议（60~150字）",
      "scorecard": {{
        "pain_intensity": 4,
        "wtp_score": 4,
        "arbitrage_edge": 4,
        "is_self_promotion": false,
        "verdict_reason": "一句话说明为什么高分通过"
      }},
      "source_platform": "product_hunt / hacker_news / cn_signals / reddit_painpoints",
      "source_url": "对应的原始链接（必须来自输入信号）",
      "signal_score": 120,
      "tags": ["AI工具", "SaaS平替", "积分制"],
      "why_now": "一句话点破跨市场套利机会所在"
    }}
  ],
  "rejected": [
    {{
      "title": "被拦截信号的原标题",
      "source_platform": "product_hunt / hacker_news / cn_signals / reddit_painpoints",
      "source_market": "原始来源市场",
      "source_url": "原始链接",
      "signal_score": 20,
      "is_self_promotion": false,
      "reject_reason": "一句话说明拦截原因"
    }}
  ]
}}
"""


def _normalize_url(url: str) -> str:
    parsed = urlparse((url or "").strip())
    return f"{parsed.netloc.lower()}{parsed.path.rstrip('/').lower()}"


def _title_similar(a: str, b: str, threshold: float = 0.82) -> bool:
    norm_a = re.sub(r"\W+", " ", a.lower()).strip()
    norm_b = re.sub(r"\W+", " ", b.lower()).strip()
    if not norm_a or not norm_b:
        return False
    return SequenceMatcher(None, norm_a, norm_b).ratio() >= threshold


def deduplicate_raw_signals(signals: list[RawSignal]) -> list[RawSignal]:
    """Deterministic pre-LLM deduplication by normalized URL and title similarity."""
    seen_urls: set[str] = set()
    kept: list[RawSignal] = []

    for item in signals:
        norm_url = _normalize_url(item.url)
        if norm_url and norm_url in seen_urls:
            continue
        if any(_title_similar(item.title, existing.title) for existing in kept):
            continue
        if norm_url:
            seen_urls.add(norm_url)
        kept.append(item)

    return kept


def apply_rule_prefilter(
    signals: list[RawSignal], criteria: GatekeeperCriteria
) -> tuple[list[RawSignal], list[RejectedSignal]]:
    """Zero-token deterministic filter for obvious Reddit self-promo and spam posts."""
    kept: list[RawSignal] = []
    rejected: list[RejectedSignal] = []

    reddit_patterns = [
        re.compile(pat, re.IGNORECASE) for pat in criteria.reddit_self_promo_patterns
    ]
    global_patterns = [
        re.compile(pat, re.IGNORECASE) for pat in criteria.global_noise_patterns
    ]

    for item in signals:
        haystack = f"{item.title}\n{item.description[:500]}"

        matched_global = next((p.pattern for p in global_patterns if p.search(haystack)), None)
        if matched_global:
            rejected.append(
                RejectedSignal(
                    title=item.title,
                    source_platform=item.source,
                    source_market=item.source_market,
                    source_url=item.url,
                    signal_score=item.score,
                    stage="rule_prefilter",
                    is_self_promotion=False,
                    reject_reason=f"命中全局噪音规则 ({matched_global})",
                )
            )
            continue

        if item.source == "reddit_painpoints" and criteria.reject_self_promotion:
            matched_promo = next(
                (p.pattern for p in reddit_patterns if p.search(haystack)), None
            )
            if matched_promo:
                rejected.append(
                    RejectedSignal(
                        title=item.title,
                        source_platform=item.source,
                        source_market=item.source_market,
                        source_url=item.url,
                        signal_score=item.score,
                        stage="rule_prefilter",
                        is_self_promotion=True,
                        reject_reason=f"疑似 Reddit 自推软广，规则预拦截 ({matched_promo})",
                    )
                )
                continue

        kept.append(item)

    return kept, rejected


def enforce_code_thresholds(
    opportunities: list[ArbitrageOpportunity],
    criteria: GatekeeperCriteria,
) -> tuple[list[ArbitrageOpportunity], list[RejectedSignal]]:
    """Deterministic Python cutoff enforcing criteria.yaml regardless of LLM leniency."""
    passed: list[ArbitrageOpportunity] = []
    blocked: list[RejectedSignal] = []

    for opp in opportunities:
        reasons: list[str] = []
        sc = opp.scorecard

        if sc is not None:
            if criteria.reject_self_promotion and sc.is_self_promotion:
                reasons.append("LLM 标记为软广/自推帖 (一票否决)")
            if sc.pain_intensity < criteria.min_pain_intensity:
                reasons.append(
                    f"痛点烈度 {sc.pain_intensity} < 最低阈值 {criteria.min_pain_intensity}"
                )
            if sc.wtp_score < criteria.min_wtp_score:
                reasons.append(
                    f"商业付费分 {sc.wtp_score} < 最低阈值 {criteria.min_wtp_score}"
                )
            if sc.arbitrage_edge < criteria.min_arbitrage_edge:
                reasons.append(
                    f"跨市场信息差 {sc.arbitrage_edge} < 最低阈值 {criteria.min_arbitrage_edge}"
                )
            if sc.total_score < criteria.min_total_score:
                reasons.append(
                    f"三维总分 {sc.total_score}/15 < 最低线 {criteria.min_total_score}/15"
                )

        if opp.mvp_difficulty > criteria.max_mvp_difficulty:
            reasons.append(
                f"MVP 难度 {opp.mvp_difficulty}/5 超出独立开发者上限 {criteria.max_mvp_difficulty}/5"
            )

        if reasons:
            blocked.append(
                RejectedSignal(
                    title=opp.project_name,
                    source_platform=opp.source_platform,
                    source_market=opp.source_market,
                    source_url=opp.source_url,
                    signal_score=opp.signal_score,
                    stage="code_threshold",
                    is_self_promotion=bool(sc.is_self_promotion) if sc else False,
                    reject_reason="；".join(reasons),
                    scorecard=sc,
                )
            )
        else:
            passed.append(opp)

    return passed, blocked


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    """Extract a JSON object even if a provider wraps it in markdown fences."""
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text).strip()

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
        if isinstance(parsed, list):
            return {"opportunities": parsed}
    except json.JSONDecodeError:
        pass

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        parsed = json.loads(text[start : end + 1])
        if isinstance(parsed, dict):
            return parsed

    raise ValueError(f"LLM output did not contain a valid JSON object: {text[:240]}")


class LLMEvaluator:
    """Evaluates raw market signals via any OpenAI-compatible chat completions API."""

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        model: str = "gpt-4o-mini",
        timeout_seconds: int = 90,
        max_opportunities: int = 15,
        criteria: GatekeeperCriteria | None = None,
    ) -> None:
        self.api_key = api_key.strip()
        self.base_url = base_url.strip() or "https://api.openai.com/v1"
        self.model = model.strip() or "gpt-4o-mini"
        self.timeout_seconds = timeout_seconds
        self.max_opportunities = max(1, max_opportunities)
        self.criteria = criteria or GatekeeperCriteria()

    def evaluate(
        self,
        signals: list[RawSignal],
        report_date: str,
        batch_size: int = 15,
    ) -> tuple[DailyReportPayload, list[RejectedSignal]]:
        """Deduplicate, gatekeep, and evaluate raw signals into report + rejected audit log."""
        if not self.api_key:
            raise ValueError(
                "LLM_API_KEY is missing. Please set LLM_API_KEY in .env or GitHub Secrets."
            )

        deduped = deduplicate_raw_signals(signals)
        dedup_dropped = len(signals) - len(deduped)

        prefiltered, rule_rejected = apply_rule_prefilter(deduped, self.criteria)
        logger.info(
            "[Gatekeeper] Raw=%d -> Deduped=%d -> After rule pre-filter=%d (blocked %d).",
            len(signals),
            len(deduped),
            len(prefiltered),
            len(rule_rejected),
        )

        if not prefiltered:
            logger.warning("[Analyzer] No signals left after rule pre-filtering.")
            report = DailyReportPayload(
                date=report_date,
                generated_at=datetime.now(timezone.utc).isoformat(),
                model=self.model,
                total_raw_signals=len(signals),
                total_rejected=len(rule_rejected),
                total_opportunities=0,
                filter_stats={
                    "dedup_dropped": dedup_dropped,
                    "rule_prefilter_rejected": len(rule_rejected),
                    "llm_gatekeeper_rejected": 0,
                    "code_threshold_rejected": 0,
                },
                summary="今日原始信号均未通过前置去噪门槛，宁缺毋滥，暂不输出商机。",
                opportunities=[],
            )
            return report, rule_rejected

        client = OpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
            timeout=self.timeout_seconds,
        )

        system_prompt = build_system_prompt(self.criteria)
        raw_opportunities: list[ArbitrageOpportunity] = []
        llm_rejected: list[RejectedSignal] = []
        summaries: list[str] = []

        # Balance across sources so Product Hunt / HN / CN / Reddit all get fair slots
        capped_signals = balance_signals_across_sources(
            prefiltered, max_total=batch_size * 3
        )
        for start in range(0, len(capped_signals), batch_size):
            chunk = capped_signals[start : start + batch_size]
            chunk_summary, chunk_opps, chunk_rej = self._evaluate_chunk(
                client, system_prompt, chunk
            )
            if chunk_summary:
                summaries.append(chunk_summary)
            raw_opportunities.extend(chunk_opps)
            llm_rejected.extend(chunk_rej)

        # Deterministic Python threshold enforcement (code has final veto!)
        threshold_passed, code_rejected = enforce_code_thresholds(
            raw_opportunities, self.criteria
        )

        # Final deduplication across batches
        final_opps: list[ArbitrageOpportunity] = []
        seen_keys: set[str] = set()
        for opp in threshold_passed:
            key = _normalize_url(opp.source_url) or opp.project_name.lower().strip()
            if key in seen_keys:
                continue
            if any(
                _title_similar(opp.project_name, kept.project_name, 0.8)
                for kept in final_opps
            ):
                continue
            seen_keys.add(key)
            final_opps.append(opp)

        # Sort by highest quality score first, then lowest MVP difficulty, then original score
        final_opps.sort(
            key=lambda item: (
                -(item.scorecard.total_score if item.scorecard else 0),
                item.mvp_difficulty,
                -item.signal_score,
            )
        )
        final_opps = final_opps[: self.max_opportunities]

        all_rejected = rule_rejected + llm_rejected + code_rejected
        report = DailyReportPayload(
            date=report_date,
            generated_at=datetime.now(timezone.utc).isoformat(),
            model=self.model,
            total_raw_signals=len(signals),
            total_rejected=len(all_rejected),
            total_opportunities=len(final_opps),
            filter_stats={
                "dedup_dropped": dedup_dropped,
                "rule_prefilter_rejected": len(rule_rejected),
                "llm_gatekeeper_rejected": len(llm_rejected),
                "code_threshold_rejected": len(code_rejected),
            },
            summary=" ".join(summaries).strip(),
            opportunities=final_opps,
        )
        return report, all_rejected

    def _evaluate_chunk(
        self, client: OpenAI, system_prompt: str, chunk: list[RawSignal]
    ) -> tuple[str, list[ArbitrageOpportunity], list[RejectedSignal]]:
        compact_inputs = [
            {
                "signal_type": classify_signal_bucket(s),
                "source_platform": s.source,
                "source_market": s.source_market,
                "title": s.title,
                "description": s.description[:550],
                "url": s.url,
                "score": s.score,
                "comments": s.comments_count,
                "tags": s.tags[:5],
            }
            for s in chunk
        ]

        user_prompt = (
            f"以下是通过前置规则预筛的 {len(compact_inputs)} 条中外市场信号（已标注 signal_type）。"
            f"请严格按分源尺子执行一票否决与三维打分：高质量商机放入 opportunities（最多 {self.max_opportunities} 条，允许为空），"
            f"噪音与不达标条目放入 rejected 并给出 reject_reason：\n\n"
            f"{json.dumps(compact_inputs, ensure_ascii=False, indent=2)}"
        )

        raw_content = self._call_chat_completion(client, system_prompt, user_prompt)
        parsed = _extract_json_object(raw_content)

        summary = str(parsed.get("summary") or "").strip()
        validated_opps: list[ArbitrageOpportunity] = []
        validated_rejected: list[RejectedSignal] = []

        for item in parsed.get("opportunities") or []:
            if not isinstance(item, dict):
                continue
            try:
                validated_opps.append(ArbitrageOpportunity.model_validate(item))
            except Exception as exc:  # noqa: BLE001
                logger.warning("[Analyzer] Skipped invalid opportunity payload: %s", exc)

        for item in parsed.get("rejected") or []:
            if not isinstance(item, dict):
                continue
            try:
                validated_rejected.append(
                    RejectedSignal(
                        title=str(item.get("title") or "未命名信号"),
                        source_platform=str(item.get("source_platform") or "unknown"),
                        source_market=str(item.get("source_market") or ""),
                        source_url=str(item.get("source_url") or ""),
                        signal_score=int(item.get("signal_score") or 0),
                        stage="llm_gatekeeper",
                        is_self_promotion=bool(item.get("is_self_promotion", False)),
                        reject_reason=str(
                            item.get("reject_reason") or "未通过 LLM 质量筛选"
                        ),
                    )
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("[Analyzer] Skipped invalid rejected payload: %s", exc)

        logger.info(
            "[Analyzer] Chunk evaluated: %d signals -> %d candidates, %d LLM-rejected.",
            len(chunk),
            len(validated_opps),
            len(validated_rejected),
        )
        return summary, validated_opps, validated_rejected

    def _call_chat_completion(
        self, client: OpenAI, system_prompt: str, user_prompt: str
    ) -> str:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        try:
            response = client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=0.2,
                max_tokens=4096,
                response_format={"type": "json_object"},
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "[Analyzer] response_format=json_object failed (%s); retrying without it.",
                exc,
            )
            response = client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=0.2,
                max_tokens=4096,
            )

        content = response.choices[0].message.content or ""
        return content.strip()
