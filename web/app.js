(() => {
  const DATA_BASE_CANDIDATES = ['../data', './data', '/data'];

  const STAGE_LABELS = {
    rule_prefilter: '规则预拦截',
    llm_gatekeeper: 'LLM 守门人',
    code_threshold: '代码硬阈值',
  };

  const state = {
    dataBase: '../data',
    report: null,
    rejectedItems: [],
    rejectedExpanded: false,
    direction: 'ALL',
    difficulty: 'ALL',
    monetization: 'ALL',
    search: '',
    sortBy: 'quality_desc',
  };

  const els = {
    dateSelect: document.getElementById('date-select'),
    mdReportLink: document.getElementById('md-report-link'),
    statTotal: document.getElementById('stat-total'),
    statRaw: document.getElementById('stat-raw'),
    statIn: document.getElementById('stat-in'),
    statOut: document.getElementById('stat-out'),
    statEasy: document.getElementById('stat-easy'),
    statRejected: document.getElementById('stat-rejected'),
    toggleRejectedBtn: document.getElementById('toggle-rejected-btn'),
    toggleRejectedLabel: document.getElementById('toggle-rejected-label'),
    rejectedPanel: document.getElementById('rejected-panel'),
    rejectedList: document.getElementById('rejected-list'),
    summaryBanner: document.getElementById('summary-banner'),
    summaryText: document.getElementById('summary-text'),
    cardsGrid: document.getElementById('cards-grid'),
    statusBox: document.getElementById('status-box'),
    searchInput: document.getElementById('search-input'),
    monetizationSelect: document.getElementById('monetization-select'),
    sortSelect: document.getElementById('sort-select'),
    metaInfo: document.getElementById('meta-info'),
    dirButtons: Array.from(document.querySelectorAll('.dir-btn')),
    diffButtons: Array.from(document.querySelectorAll('.diff-btn')),
  };

  function escapeHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  async function fetchJsonWithFallback(filename) {
    const candidates = [state.dataBase, ...DATA_BASE_CANDIDATES.filter((b) => b !== state.dataBase)];
    let lastError = null;

    for (const base of candidates) {
      try {
        const res = await fetch(`${base}/${filename}?t=${Date.now()}`);
        if (!res.ok) continue;
        const json = await res.json();
        state.dataBase = base;
        return json;
      } catch (err) {
        lastError = err;
      }
    }
    throw lastError || new Error(`无法加载 ${filename}`);
  }

  function renderDifficultyMeter(level) {
    const num = Math.max(1, Math.min(5, Number(level) || 3));
    const colorClass =
      num <= 2
        ? 'bg-emerald-400'
        : num === 3
        ? 'bg-amber-400'
        : 'bg-rose-400';

    const bars = Array.from({ length: 5 }, (_, idx) => {
      const filled = idx < num;
      return `<span class="h-1.5 w-3 rounded-full ${filled ? colorClass : 'bg-slate-700'}"></span>`;
    }).join('');

    return `
      <div class="flex items-center gap-1.5" title="MVP 复刻难度：${num}/5">
        <div class="flex items-center gap-0.5">${bars}</div>
        <span class="text-xs font-semibold text-slate-300">难度 ${num}/5</span>
      </div>
    `;
  }

  function renderScorecardBar(sc) {
    if (!sc) return '';
    const total = Number(sc.total_score || (sc.pain_intensity + sc.wtp_score + sc.arbitrage_edge));
    const badgeColor =
      total >= 13
        ? 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40'
        : total >= 11
        ? 'bg-sky-500/20 text-sky-300 border-sky-500/40'
        : 'bg-slate-800 text-slate-300 border-slate-700';

    return `
      <div class="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-950/70 border border-slate-800/90 px-3 py-2 text-[11px]">
        <span class="px-2 py-0.5 rounded-md font-semibold border ${badgeColor}">质量分 ${total}/15</span>
        <div class="flex items-center gap-2.5 text-slate-400">
          <span>痛点 <strong class="text-slate-200">${Number(sc.pain_intensity)}</strong></span>
          <span>付费 <strong class="text-slate-200">${Number(sc.wtp_score)}</strong></span>
          <span>信息差 <strong class="text-slate-200">${Number(sc.arbitrage_edge)}</strong></span>
        </div>
      </div>
    `;
  }

  function renderCard(opp) {
    const isOutbound = opp.arbitrage_direction === '中转外';
    const dirStyle = isOutbound
      ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35'
      : 'bg-sky-500/15 text-sky-300 border-sky-500/35';

    const isCreditPack = opp.monetization_model === '积分包';
    const modelStyle = isCreditPack
      ? 'bg-amber-500/15 text-amber-300 border-amber-500/35'
      : 'bg-violet-500/15 text-violet-300 border-violet-500/35';

    const tagsHtml = (opp.tags || [])
      .slice(0, 4)
      .map(
        (tag) =>
          `<span class="px-2 py-0.5 text-[11px] rounded-md bg-slate-800/90 text-slate-300 border border-slate-700/70">#${escapeHtml(tag)}</span>`
      )
      .join('');

    const safeUrl =
      opp.source_url && /^https?:\/\//i.test(opp.source_url) ? opp.source_url : '';

    return `
      <article class="glass-card rounded-2xl border border-slate-800/90 hover:border-sky-500/45 transition flex flex-col justify-between p-5 shadow-lg shadow-black/20">
        <div>
          <!-- Badges + Difficulty -->
          <div class="flex items-center justify-between gap-2 flex-wrap">
            <div class="flex items-center gap-1.5">
              <span class="px-2.5 py-0.5 rounded-full text-xs font-semibold border ${dirStyle}">
                ${escapeHtml(opp.arbitrage_direction)}
              </span>
              <span class="px-2.5 py-0.5 rounded-full text-xs font-medium border ${modelStyle}">
                ${escapeHtml(opp.monetization_model)}
              </span>
            </div>
            ${renderDifficultyMeter(opp.mvp_difficulty)}
          </div>

          <!-- Title & Source -->
          <h2 class="mt-3.5 text-lg font-bold text-white leading-snug">
            ${escapeHtml(opp.project_name)}
          </h2>
          <div class="mt-1 flex items-center gap-2 text-xs text-slate-400">
            <span>${escapeHtml(opp.source_market)}</span>
            ${
              opp.signal_score
                ? `<span class="text-slate-600">•</span><span class="text-slate-300">🔥 热度 ${Number(opp.signal_score)}</span>`
                : ''
            }
          </div>

          ${renderScorecardBar(opp.scorecard)}

          ${
            opp.why_now
              ? `<p class="mt-3 text-xs text-sky-300/90 bg-sky-500/10 border border-sky-500/20 rounded-lg px-3 py-2 leading-relaxed">⚡ ${escapeHtml(opp.why_now)}</p>`
              : ''
          }

          <!-- Core Pain Point -->
          <div class="mt-4">
            <div class="text-[11px] font-semibold uppercase tracking-wider text-slate-400">核心痛点</div>
            <p class="mt-1 text-sm text-slate-200 leading-relaxed">
              ${escapeHtml(opp.core_pain_point)}
            </p>
          </div>

          <!-- Credit Pack Idea -->
          <div class="mt-4 rounded-xl bg-amber-500/10 border border-amber-500/25 p-3.5">
            <div class="text-xs font-semibold text-amber-300">💡 Token 积分包改造建议</div>
            <p class="mt-1.5 text-xs sm:text-sm text-amber-50/90 leading-relaxed">
              ${escapeHtml(opp.credit_pack_idea)}
            </p>
          </div>
        </div>

        <!-- Footer -->
        <div class="mt-5 pt-3.5 border-t border-slate-800/80 flex items-center justify-between gap-2 flex-wrap">
          <div class="flex flex-wrap gap-1.5">${tagsHtml}</div>
          ${
            safeUrl
              ? `<a href="${escapeHtml(safeUrl)}" target="_blank" rel="noopener noreferrer" class="text-xs font-medium text-sky-400 hover:text-sky-300 transition shrink-0">来源链接 ↗</a>`
              : `<span class="text-xs text-slate-600">暂无外链</span>`
          }
        </div>
      </article>
    `;
  }

  function renderRejectedPanel() {
    if (!state.rejectedItems || state.rejectedItems.length === 0) {
      els.rejectedList.innerHTML =
        '<div class="text-slate-400 py-2">该日期暂无被拦截噪音记录。</div>';
      return;
    }

    els.rejectedList.innerHTML = state.rejectedItems
      .map((item) => {
        const stageLabel = STAGE_LABELS[item.stage] || item.stage || '守门拦截';
        const promoTag = item.is_self_promotion
          ? '<span class="px-1.5 py-0.5 rounded bg-rose-500/25 text-rose-200 border border-rose-500/40">软广/自推</span>'
          : '';
        const safeUrl =
          item.source_url && /^https?:\/\//i.test(item.source_url) ? item.source_url : '';
        return `
          <div class="rounded-lg bg-slate-950/75 border border-slate-800/90 px-3.5 py-2.5 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <div class="space-y-1">
              <div class="flex flex-wrap items-center gap-1.5">
                <span class="px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">${escapeHtml(stageLabel)}</span>
                ${promoTag}
                <span class="font-medium text-slate-200">${escapeHtml(item.title)}</span>
              </div>
              <div class="text-rose-300/90">拦截原因：${escapeHtml(item.reject_reason)}</div>
            </div>
            ${
              safeUrl
                ? `<a href="${escapeHtml(safeUrl)}" target="_blank" rel="noopener noreferrer" class="text-slate-400 hover:text-sky-300 shrink-0">查看原帖 ↗</a>`
                : ''
            }
          </div>
        `;
      })
      .join('');
  }

  function updateStats(report) {
    const items = report.opportunities || [];
    const inCount = items.filter((i) => i.arbitrage_direction === '外转中').length;
    const outCount = items.filter((i) => i.arbitrage_direction === '中转外').length;
    const easyCount = items.filter((i) => Number(i.mvp_difficulty) <= 2).length;
    const rejectedCount =
      typeof report.total_rejected === 'number'
        ? report.total_rejected
        : state.rejectedItems.length;

    els.statTotal.textContent = String(items.length);
    els.statRaw.textContent = `原始信号 ${report.total_raw_signals ?? '-'}`;
    els.statIn.textContent = String(inCount);
    els.statOut.textContent = String(outCount);
    els.statEasy.textContent = String(easyCount);
    els.statRejected.textContent = String(rejectedCount);

    if (report.summary) {
      els.summaryText.textContent = report.summary;
      els.summaryBanner.classList.remove('hidden');
    } else {
      els.summaryBanner.classList.add('hidden');
    }

    const formattedTime = report.generated_at
      ? new Date(report.generated_at).toLocaleString('zh-CN')
      : '-';
    els.metaInfo.textContent = `模型：${report.model || '-'} | 更新时间：${formattedTime}`;

    if (report.date) {
      els.mdReportLink.href = `${state.dataBase}/${report.date}.md`;
    }
  }

  function applyFiltersAndRender() {
    if (!state.report) return;
    const items = [...(state.report.opportunities || [])];
    const keyword = state.search.trim().toLowerCase();

    const filtered = items.filter((item) => {
      if (state.direction !== 'ALL' && item.arbitrage_direction !== state.direction) {
        return false;
      }
      if (state.difficulty === 'EASY' && Number(item.mvp_difficulty) > 2) {
        return false;
      } else if (
        state.difficulty !== 'ALL' &&
        state.difficulty !== 'EASY' &&
        Number(item.mvp_difficulty) !== Number(state.difficulty)
      ) {
        return false;
      }
      if (state.monetization !== 'ALL' && item.monetization_model !== state.monetization) {
        return false;
      }
      if (keyword) {
        const haystack = [
          item.project_name,
          item.source_market,
          item.core_pain_point,
          item.credit_pack_idea,
          item.why_now,
          ...(item.tags || []),
        ]
          .join(' ')
          .toLowerCase();
        if (!haystack.includes(keyword)) return false;
      }
      return true;
    });

    filtered.sort((a, b) => {
      const qa = a.scorecard?.total_score ?? 0;
      const qb = b.scorecard?.total_score ?? 0;
      if (state.sortBy === 'quality_desc') {
        return (qb - qa) || (a.mvp_difficulty - b.mvp_difficulty);
      }
      if (state.sortBy === 'difficulty_asc') {
        return (a.mvp_difficulty - b.mvp_difficulty) || (qb - qa);
      }
      if (state.sortBy === 'difficulty_desc') {
        return (b.mvp_difficulty - a.mvp_difficulty) || (qb - qa);
      }
      return (b.signal_score || 0) - (a.signal_score || 0);
    });

    if (filtered.length === 0) {
      els.cardsGrid.innerHTML = '';
      els.statusBox.textContent = '没有符合当前筛选条件的商机，试试切换方向或放宽难度筛选。';
      els.statusBox.classList.remove('hidden');
      return;
    }

    els.statusBox.classList.add('hidden');
    els.cardsGrid.innerHTML = filtered.map(renderCard).join('');
  }

  function updateButtonGroup(buttons, activeAttr, activeValue, activeClasses) {
    const inactiveClasses = ['bg-slate-900', 'text-slate-300', 'border-slate-700'];
    buttons.forEach((btn) => {
      const isActive = btn.dataset[activeAttr] === activeValue;
      activeClasses.forEach((cls) => btn.classList.toggle(cls, isActive));
      inactiveClasses.forEach((cls) => btn.classList.toggle(cls, !isActive));
    });
  }

  async function loadRejectedForDate(reportDate) {
    state.rejectedItems = [];
    if (!reportDate) return;
    try {
      const payload = await fetchJsonWithFallback(`rejected/${reportDate}.json`);
      state.rejectedItems = payload.rejected || [];
    } catch {
      state.rejectedItems = [];
    }
    renderRejectedPanel();
  }

  async function loadReport(dateOrLatest) {
    els.statusBox.textContent = '正在加载雷达数据...';
    els.statusBox.classList.remove('hidden');
    els.cardsGrid.innerHTML = '';

    const filename = dateOrLatest === 'latest' ? 'latest.json' : `${dateOrLatest}.json`;
    try {
      const report = await fetchJsonWithFallback(filename);
      state.report = report;
      await loadRejectedForDate(report.date);
      updateStats(report);
      applyFiltersAndRender();
    } catch (err) {
      els.statusBox.innerHTML = `
        <div class="text-rose-400 font-medium">数据加载失败</div>
        <div class="mt-2 text-xs text-slate-400">
          请通过 HTTP 服务器访问（例如在仓库根目录运行 <code class="px-1.5 py-0.5 rounded bg-slate-800 text-sky-300">python -m http.server 8000</code> 后打开 <code class="px-1.5 py-0.5 rounded bg-slate-800 text-sky-300">http://localhost:8000/web/</code>）。
        </div>
      `;
      console.error(err);
    }
  }

  async function init() {
    els.dirButtons.forEach((btn) => {
      btn.addEventListener('click', () => {
        state.direction = btn.dataset.direction;
        updateButtonGroup(els.dirButtons, 'direction', state.direction, [
          'bg-sky-500/20',
          'text-sky-300',
          'border-sky-500/40',
        ]);
        applyFiltersAndRender();
      });
    });

    els.diffButtons.forEach((btn) => {
      btn.addEventListener('click', () => {
        state.difficulty = btn.dataset.difficulty;
        updateButtonGroup(els.diffButtons, 'difficulty', state.difficulty, [
          'bg-amber-500/20',
          'text-amber-300',
          'border-amber-500/40',
        ]);
        applyFiltersAndRender();
      });
    });

    els.searchInput.addEventListener('input', (e) => {
      state.search = e.target.value;
      applyFiltersAndRender();
    });

    els.monetizationSelect.addEventListener('change', (e) => {
      state.monetization = e.target.value;
      applyFiltersAndRender();
    });

    els.sortSelect.addEventListener('change', (e) => {
      state.sortBy = e.target.value;
      applyFiltersAndRender();
    });

    els.dateSelect.addEventListener('change', (e) => {
      loadReport(e.target.value);
    });

    els.toggleRejectedBtn.addEventListener('click', () => {
      state.rejectedExpanded = !state.rejectedExpanded;
      els.rejectedPanel.classList.toggle('hidden', !state.rejectedExpanded);
      els.toggleRejectedLabel.textContent = state.rejectedExpanded ? '收起 ▴' : '抽检 ▾';
    });

    try {
      const manifest = await fetchJsonWithFallback('index.json');
      const dates = manifest.dates || [];
      if (dates.length > 0) {
        els.dateSelect.innerHTML = dates
          .map((d, idx) => `<option value="${escapeHtml(d)}">${escapeHtml(d)}${idx === 0 ? ' (最新)' : ''}</option>`)
          .join('');
        await loadReport(dates[0]);
        return;
      }
    } catch {
      // Fallback straight to latest.json
    }

    await loadReport('latest');
  }

  init();
})();
