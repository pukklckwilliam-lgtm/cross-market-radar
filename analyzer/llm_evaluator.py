"""OpenAI-compatible LLM deduplication & cross-market arbitrage evaluator.

Takes raw signals from multiple scrapers, deduplicates overlapping items, and
evaluates each opportunity into a strict JSON schema covering:
- project_name
- source_market
- monetization_model ("订阅" | "积分包")
- core_pain_point
- arbitrage_direction ("中转外" | "外转中")
- mvp_difficulty (1..5)
- credit_pack_idea
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Any, Literal
from urllib.parse import urlparse

from openai import OpenAI
from pydantic import BaseModel, Field, field_validator

from scrapers.base import RawSignal

logger = logging.getLogger(__name__)


class ArbitrageOpportunity(BaseModel):
    """Strict output schema for a single cross-market arbitrage opportunity."""

    project_name: str = Field(..., min_length=1, description="项目或商机名称")
    source_market: str = Field(..., min_length=1, description="原始来源市场，如 海外 Product Hunt / Reddit r/SaaS / 中国本土")
    monetization_model: Literal["订阅", "积分包"] = Field(
        ..., description="原始或最适配的变现模式：订阅 或 积分包"
    )
    core_pain_point: str = Field(..., min_length=1, description="核心用户痛点与未满足需求")
    arbitrage_direction: Literal["中转外", "外转中"] = Field(
        ..., description="套利方向：中转外 或 外转中"
    )
    mvp_difficulty: int = Field(..., ge=1, le=5, description="独立开发者 MVP 复刻难度（1=最简单，5=最难）")
    credit_pack_idea: str = Field(
        ..., min_length=1, description="如何改造成按量付费 / Token 积分包变现的具体建议"
    )

    # Auxiliary metadata for dashboard rendering & traceability
    source_platform: str = Field(default="unknown", description="采集平台标识")
    source_url: str = Field(default="", description="原始链接")
    signal_score: int = Field(default=0, ge=0, description="原始票数/点赞数")
    tags: list[str] = Field(default_factory=list, description="关键词标签")
    why_now: str = Field(default="", description="一句话跨市场信息差/套利逻辑")

    @field_validator("monetization_model", mode="before")
    @classmethod
    def _normalize_monetization(cls, value: Any) -> str:
        text = str(value or "").strip().lower()
        if any(token in text for token in ("积分", "credit", "token", "payg", "按量", "按次", "一次性")):
            return "积分包"
        return "订阅"

    @field_validator("arbitrage_direction", mode="before")
    @classmethod
    def _normalize_direction(cls, value: Any) -> str:
        text = str(value or "").strip().lower()
        if any(token in text for token in ("中转外", "出海", "cn2global", "cn->global", "china to")):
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


class DailyReportPayload(BaseModel):
    """Top-level daily JSON file saved under data/YYYY-MM-DD.json."""

    date: str
    generated_at: str
    model: str
    total_raw_signals: int
    total_opportunities: int
    summary: str = ""
    opportunities: list[ArbitrageOpportunity] = Field(default_factory=list)


SYSTEM_PROMPT = """你是一位资深的「中外 AI 应用与微商机跨市场套利」独立产品顾问，专门帮助独立开发者和小团队发掘中美/中外市场之间的信息差、价格差与商业模式套利机会。

你的任务：
1. 阅读来自 Product Hunt（海外热门 AI/工具）和 Reddit（r/SaaS, r/Entrepreneur, r/apps 等高赞吐槽帖）的原始信号。
2. 剔除纯水帖、无商业价值的新闻、泛泛而谈的讨论，并将语义重复或指向同一类工具的信号合并去重。
3. 从中提炼出最具实操价值的跨市场微商机，并严格按照指定 JSON 格式输出（全部使用简体中文描述，专有名词可保留英文）。

评估原则：
- **外转中**：海外已验证付费意愿但国内缺少顺手、低门槛、支持微信/支付宝或本地化场景的平替工具（例如海外高价月订阅 SaaS，国内用户更偏好免登录/微信小程序/一次性积分包）。
- **中转外**：国内已经卷到极致的成熟 AI 玩法、垂直效率工具或低成本工作流，适合包装成英文独立站/Chrome 插件/轻量微 SaaS 收割海外高客单价市场（尤其是 Reddit 用户正在吐槽现有竞品 "too expensive" 的场景）。
- **credit_pack_idea**：必须给出具体、可落地的「Token 积分包 / 按次计费」改造方案（例如：定价梯度、单次消耗锚点、如何规避订阅疲劳、如何提高首单转化率），避免空话。
- **mvp_difficulty**（1~5 整数）：
  - 1 = 周末 2 天即可上线（纯 Prompt/现成 API 封装 + 轻量前端）
  - 2 = 1 周内上线（简单工作流 + 支付 + 积分体系）
  - 3 = 2~3 周上线（需要多步管线、插件形态或特定数据源集成）
  - 4 = 1 个月以上（较重工程/音视频处理/复杂编辑器）
  - 5 = 高壁垒（重基础设施、强双边网络效应或合规壁垒）

严格输出一个合法的 JSON 对象，结构如下，不要输出任何额外说明或 Markdown 代码块：
{
  "summary": "用 2-3 句话概括今日跨市场套利核心趋势与最值得动手的 1 个方向",
  "opportunities": [
    {
      "project_name": "项目或商机名称（简洁有力）",
      "source_market": "原始来源市场，例如：海外 Product Hunt / 海外 Reddit r/SaaS",
      "monetization_model": "订阅 或 积分包（只能二选一）",
      "core_pain_point": "核心痛点与用户吐槽点（60~140字）",
      "arbitrage_direction": "外转中 或 中转外（只能二选一）",
      "mvp_difficulty": 2,
      "credit_pack_idea": "具体的 Token 积分包改造与定价建议（60~150字）",
      "source_platform": "product_hunt 或 reddit_painpoints",
      "source_url": "对应的原始链接（必须来自输入信号）",
      "signal_score": 120,
      "tags": ["AI工具", "SaaS平替", "积分制"],
      "why_now": "一句话点破跨市场套利机会所在"
    }
  ]
}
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
    ) -> None:
        self.api_key = api_key.strip()
        self.base_url = base_url.strip() or "https://api.openai.com/v1"
        self.model = model.strip() or "gpt-4o-mini"
        self.timeout_seconds = timeout_seconds
        self.max_opportunities = max(1, max_opportunities)

    def evaluate(
        self,
        signals: list[RawSignal],
        report_date: str,
        batch_size: int = 25,
    ) -> DailyReportPayload:
        """Deduplicate and evaluate raw signals into a validated DailyReportPayload."""
        if not self.api_key:
            raise ValueError(
                "LLM_API_KEY is missing. Please set LLM_API_KEY in .env or GitHub Secrets."
            )

        deduped = deduplicate_raw_signals(signals)
        if not deduped:
            logger.warning("[Analyzer] No signals available for LLM evaluation.")
            return DailyReportPayload(
                date=report_date,
                generated_at=datetime.now(timezone.utc).isoformat(),
                model=self.model,
                total_raw_signals=0,
                total_opportunities=0,
                summary="今日未采集到有效原始信号，请检查数据源配置或网络状态。",
                opportunities=[],
            )

        client = OpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
            timeout=self.timeout_seconds,
        )

        all_opportunities: list[ArbitrageOpportunity] = []
        summaries: list[str] = []

        # Cap input volume to top signals to control token cost and keep quality high
        capped_signals = deduped[: batch_size * 2]
        for start in range(0, len(capped_signals), batch_size):
            chunk = capped_signals[start : start + batch_size]
            chunk_summary, chunk_opps = self._evaluate_chunk(client, chunk)
            if chunk_summary:
                summaries.append(chunk_summary)
            all_opportunities.extend(chunk_opps)

        # Final deduplication across batches by project_name / source_url
        final_opps: list[ArbitrageOpportunity] = []
        seen_keys: set[str] = set()
        for opp in all_opportunities:
            key = _normalize_url(opp.source_url) or opp.project_name.lower().strip()
            if key in seen_keys:
                continue
            if any(_title_similar(opp.project_name, kept.project_name, 0.8) for kept in final_opps):
                continue
            seen_keys.add(key)
            final_opps.append(opp)

        # Sort by easiest MVP first, then highest original signal score
        final_opps.sort(key=lambda item: (item.mvp_difficulty, -item.signal_score))
        final_opps = final_opps[: self.max_opportunities]

        return DailyReportPayload(
            date=report_date,
            generated_at=datetime.now(timezone.utc).isoformat(),
            model=self.model,
            total_raw_signals=len(signals),
            total_opportunities=len(final_opps),
            summary=" ".join(summaries).strip(),
            opportunities=final_opps,
        )

    def _evaluate_chunk(
        self, client: OpenAI, chunk: list[RawSignal]
    ) -> tuple[str, list[ArbitrageOpportunity]]:
        compact_inputs = [
            {
                "source_platform": s.source,
                "source_market": s.source_market,
                "title": s.title,
                "description": s.description[:500],
                "url": s.url,
                "score": s.score,
                "comments": s.comments_count,
                "tags": s.tags[:5],
            }
            for s in chunk
        ]

        user_prompt = (
            f"以下是今日采集到的 {len(compact_inputs)} 条原始市场信号。"
            f"请去重并筛选出最多 {self.max_opportunities} 条最有跨市场套利潜力的商机，"
            f"严格返回 JSON：\n\n"
            f"{json.dumps(compact_inputs, ensure_ascii=False, indent=2)}"
        )

        raw_content = self._call_chat_completion(client, user_prompt)
        parsed = _extract_json_object(raw_content)

        summary = str(parsed.get("summary") or "").strip()
        raw_opps = parsed.get("opportunities") or []
        validated: list[ArbitrageOpportunity] = []

        for item in raw_opps:
            if not isinstance(item, dict):
                continue
            try:
                validated.append(ArbitrageOpportunity.model_validate(item))
            except Exception as exc:  # noqa: BLE001
                logger.warning("[Analyzer] Skipped invalid opportunity payload: %s", exc)

        logger.info(
            "[Analyzer] Chunk evaluated: %d raw signals -> %d validated opportunities.",
            len(chunk),
            len(validated),
        )
        return summary, validated

    def _call_chat_completion(self, client: OpenAI, user_prompt: str) -> str:
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]

        try:
            response = client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=0.3,
                response_format={"type": "json_object"},
            )
        except Exception as exc:  # noqa: BLE001
            # Some OpenAI-compatible gateways reject response_format=json_object
            logger.warning(
                "[Analyzer] response_format=json_object failed (%s); retrying without it.",
                exc,
            )
            response = client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=0.3,
            )

        content = response.choices[0].message.content or ""
        return content.strip()
