# 📡 Cross-Market Radar

> **中外 AI 应用与微商机跨市场套利雷达（V1 MVP）**
>
> 每日自动抓取海外热门 AI/工具产品（Product Hunt）与高赞用户痛点吐槽（Reddit），通过 OpenAI 兼容大模型去重并提炼「外转中 / 中转外」套利机会与 **Token 积分包** 变现方案，自动输出 JSON + Markdown 日报、更新静态看板并推送至飞书 / Discord / Telegram。

---

## ✨ 核心特性

- **中外双向四源采集（零 Key 也能全跑通）**
  - `scrapers/product_hunt.py`（海外供给 → 外转中）：优先使用 Product Hunt GraphQL API v2，未配置 Token 自动降级公开 Atom Feed。
  - `scrapers/hacker_news.py`（海外痛点 + Show HN → 中转外/外转中）：官方 Algolia API，零 Key 且永不封 GitHub Actions IP，抓高赞 `Ask HN` 痛点与 `Show HN` 独立工具。
  - `scrapers/cn_signals.py`（中国本土供给 → 中转外）：抓取 **V2EX「分享创造 / 奇思妙想」** 与 **少数派 RSS**，专门挖掘国内高完成度 AI 小工具与效率工作流包装出海赚美元。
  - `scrapers/reddit_painpoints.py`（海外痛点吐槽 → 中转外）：针对 `r/SaaS`、`r/Entrepreneur`、`r/apps` 抓取 `"alternative"`、`"too expensive"`、`"is there an app"`；支持 OAuth → Public JSON → RSS 三级降级。
- **三层防噪音守门人（Gatekeeper）与严格 Schema 校验**
  - [criteria.yaml](criteria.yaml)：集中管理硬阈值、Reddit 软广正则黑名单与 Few-Shot 正反样本，无需改代码即可按你的商业眼光调优。
  - `analyzer/llm_evaluator.py`：支持 OpenAI、DeepSeek、OpenRouter、Moonshot (Kimi)、阿里云百炼等所有 OpenAI 兼容接口。执行 **零 Token 规则预拦截（屏蔽明显自推软广/招聘水帖） → LLM 黑名单一票否决与 3 维打分（痛点烈度 / 付费证据 / 信息差，允许返回空列表绝不凑数） → Python 代码硬阈值截断**，并把被屏蔽条目写入 `data/rejected/YYYY-MM-DD.json` 供抽检。
  - 通过 Pydantic 严格保障输出字段：`project_name`、`source_market`、`monetization_model`（订阅 / 积分包）、`core_pain_point`、`arbitrage_direction`（中转外 / 外转中）、`mvp_difficulty`（1-5 分）、`credit_pack_idea` 及 `scorecard`。
- **零构建极简静态看板**
  - `web/` 基于纯 HTML + Tailwind CSS CDN + 原生 JS，直接读取 `data/latest.json` 与 `data/index.json`。
  - 支持按 **套利方向**、**MVP 难度**、**变现模式**、**历史日期** 与 **关键词** 实时筛选，零配置部署到 GitHub Pages 或 Vercel。
- **全自动每日流水线 + 多渠道推送**
  - `.github/workflows/daily_run.yml` 每天 UTC 00:00（北京时间 08:00）自动运行抓取 → 分析 → 提交 `data/` → 推送飞书 / Discord / Telegram。

---

## 📁 目录结构

```text
cross-market-radar/
├── .github/
│   └── workflows/
│       └── daily_run.yml        # 每天 UTC 00:00 自动运行并提交结果 + Webhook 推送
├── scrapers/
│   ├── __init__.py
│   ├── base.py                  # RawSignal 统一数据模型与 HTTP 重试封装
│   ├── product_hunt.py          # Product Hunt 每日热门 AI/工具采集（海外供给）
│   ├── hacker_news.py           # Hacker News Ask HN 痛点与 Show HN 采集（零 Key 稳定源）
│   ├── cn_signals.py            # V2EX 分享创造/奇思妙想 + 少数派（中国本土「中转外」源）
│   └── reddit_painpoints.py     # Reddit 高赞吐槽帖采集（OAuth + JSON + RSS 降级）
├── analyzer/
│   ├── __init__.py
│   ├── llm_evaluator.py         # 去重 + OpenAI 兼容 LLM 评估 + Pydantic 严格 Schema
│   └── report_generator.py      # 生成 YYYY-MM-DD.json / YYYY-MM-DD.md / latest.json / index.json
├── notifier/
│   ├── __init__.py
│   └── webhook.py               # 飞书 / Discord / Telegram 每日简报推送
├── data/
│   ├── raw/                     # 按日期保存原始抓取数据 (YYYY-MM-DD.json)
│   ├── rejected/                # 按日期保存被拦截噪音及理由 (YYYY-MM-DD.json，方便抽检调优)
│   ├── YYYY-MM-DD.json          # 每日结构化商机 JSON
│   ├── YYYY-MM-DD.md            # 每日可读 Markdown 报告
│   ├── latest.json              # 最新一期数据（供前端看板直接读取）
│   └── index.json               # 历史报告日期索引
├── web/
│   ├── index.html               # 极简静态看板页面（含质量分展示与噪音抽检面板）
│   └── app.js                   # 筛选、排序与卡片渲染逻辑
├── criteria.yaml                # 质量阈值、软广黑名单与 Few-Shot 正反样本配置
├── config.py                    # 统一环境变量配置加载器
├── main.py                      # 全流程 CLI 入口
├── index.html                   # 根路径自动跳转至 /web/（适配 GitHub Pages / Vercel）
├── requirements.txt             # Python 3.11+ 依赖
└── .env.example                 # 环境变量模板（切勿提交真实 .env）
```

---

## 🚀 快速开始（本地 3 分钟跑通）

### 1. 环境准备

确保已安装 **Python 3.11+**，克隆仓库并安装依赖：

```bash
git clone https://github.com/pukklckwilliam-lgtm/cross-market-radar.git
cd cross-market-radar

python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

### 2. 配置环境变量

复制 `.env.example` 为 `.env`，**最少只需填写 `LLM_API_KEY`** 即可跑通全流程：

```bash
cp .env.example .env
```

常见大模型配置示例：

| 服务商 | `LLM_BASE_URL` | `LLM_MODEL` 推荐 |
| :--- | :--- | :--- |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| OpenRouter | `https://openrouter.ai/api/v1` | `openai/gpt-4o-mini` |
| Moonshot (Kimi) | `https://api.moonshot.cn/v1` | `moonshot-v1-8k` |
| 阿里云百炼 | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` |

### 3. 运行全流程

```bash
# 完整运行（抓取 -> LLM 分析 -> 生成 JSON/MD -> Webhook 推送）
python main.py

# 仅本地测试，跳过 Webhook 推送
python main.py --skip-notify

# 复用当天已抓取的原始数据重新跑 LLM 分析
python main.py --skip-scrape --date 2026-12-29

# 离线连通性测试（不消耗 LLM Token、不发推送，验证数据结构与落盘）
python main.py --skip-scrape --date 2026-12-29 --dry-run
```

### 4. 本地预览静态看板

在仓库根目录启动本地静态服务：

```bash
python -m http.server 8000
```

浏览器打开：`http://localhost:8000/web/`

---

## 🤖 GitHub Actions 自动运行配置

进入你的 GitHub 仓库 → **Settings → Secrets and variables → Actions → New repository secret**，按需添加以下 Secrets：

| Secret 名称 | 是否必填 | 说明 |
| :--- | :-: | :--- |
| `LLM_API_KEY` | **必填** | OpenAI 兼容大模型 API Key |
| `LLM_BASE_URL` | 可选 | 接口地址，默认 `https://api.openai.com/v1` |
| `LLM_MODEL` | 可选 | 模型名称，默认 `gpt-4o-mini` |
| `PRODUCTHUNT_API_TOKEN` | 可选 | Product Hunt Developer Token（不填则自动走 Atom Feed） |
| `REDDIT_CLIENT_ID` | 可选 | Reddit App Client ID（推荐配置，避免 Actions IP 限流） |
| `REDDIT_CLIENT_SECRET` | 可选 | Reddit App Client Secret |
| `FEISHU_WEBHOOK_URL` | 可选 | 飞书自定义机器人 Webhook URL |
| `FEISHU_WEBHOOK_SECRET` | 可选 | 飞书机器人签名密钥（如开启了安全加签） |
| `DISCORD_WEBHOOK_URL` | 可选 | Discord 频道 Webhook URL |
| `TELEGRAM_BOT_TOKEN` | 可选 | Telegram Bot Token（需与 `TELEGRAM_CHAT_ID` 同时配置） |
| `TELEGRAM_CHAT_ID` | 可选 | Telegram 接收群组或个人 Chat ID |
| `DASHBOARD_URL` | 可选 | 部署后的看板地址（会附带在每日推送卡片的跳转按钮中） |

配置完成后，可以到仓库的 **Actions → Daily Cross-Market Radar → Run workflow** 手动触发一次验证（也可勾选 `dry_run` 先做无 Key 测试）。

---

## 🌐 一键部署静态看板

### 方式一：GitHub Pages（最省心，全免费）

1. 打开仓库 **Settings → Pages**
2. **Build and deployment → Source** 选择 **Deploy from a branch**
3. Branch 选择 `main`，目录选择 `/ (root)`，点击 Save
4. 几分钟后访问 `https://<你的用户名>.github.io/cross-market-radar/`（根路径会自动跳转到 `/web/`），每天 Actions 提交新数据后看板自动刷新！

### 方式二：Vercel

1. 在 [Vercel](https://vercel.com/new) 中导入本仓库
2. Framework Preset 选择 **Other**，保持 Root Directory 为仓库根目录，Build Command 留空
3. 点击 Deploy 即可上线，每次 GitHub Actions 自动提交 `data/` 后 Vercel 会自动同步最新数据。

---

## 🧩 输出 JSON 结构规范

每日生成的 `data/YYYY-MM-DD.json`（及 `data/latest.json`）遵循严格结构：

```json
{
  "date": "2026-12-29",
  "generated_at": "2026-12-29T00:05:00+00:00",
  "model": "gpt-4o-mini",
  "total_raw_signals": 32,
  "total_opportunities": 10,
  "summary": "今日跨市场套利核心趋势总结...",
  "opportunities": [
    {
      "project_name": "项目或商机名称",
      "source_market": "海外 Reddit r/SaaS",
      "monetization_model": "积分包",
      "core_pain_point": "核心痛点描述",
      "arbitrage_direction": "中转外",
      "mvp_difficulty": 2,
      "credit_pack_idea": "如何改造成卖 Token 积分包的具体建议",
      "source_platform": "reddit_painpoints",
      "source_url": "https://www.reddit.com/...",
      "signal_score": 146,
      "tags": ["SaaS平替", "积分制"],
      "why_now": "一句话跨市场套利逻辑"
    }
  ]
}
```

---

## 🗺️ V2 扩展方向

得益于 `scrapers/base.py` 的 `BaseScraper` 抽象，后续只需新增一个文件即可接入更多中外信号源：
- 海外：Hacker News (`Show HN` / `Ask HN`)、Indie Hackers、Chrome Web Store 差评挖掘
- 国内：小红书高频需求词、即刻 AI 话题、少数派 / V2EX 痛点贴
- 分析：历史商机去重记忆库（跨天去重）与竞品定价自动对比

---

## 📄 License

MIT
