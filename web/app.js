(() => {
  const DATA_BASE_CANDIDATES = ['../data', './data', '/data'];

  const state = {
    dataBase: '../data',
    report: null,
    direction: 'ALL',
    difficulty: 'ALL',
    monetization: 'ALL',
    search: '',
    sortBy: 'difficulty_asc',
  };

  const els = {
    dateSelect: document.getElementById('date-select'),
    mdReportLink: document.getElementById('md-report-link'),
    statTotal: document.getElementById('stat-total'),
    statRaw: document.getElementById('stat-raw'),
    statIn: document.getElementById('stat-in'),
    statOut: document.getElementById('stat-out'),
    statEasy: document.getElementById('stat-easy'),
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
      return `<span class="h-1.5 w-3.5 rounded-full ${filled ? colorClass : 'bg-slate-700'}"></span>`;
    }).join('');

    return `
      <div class="flex items-center gap-1.5" title="MVP 复刻难度：${num}/5">
        <div class="flex items-center gap-0.5">${bars}</div>
        <span class="text-xs font-semibold text-slate-300">${num}/5</span>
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

  function updateStats(report) {
    const items = report.opportunities || [];
    const inCount = items.filter((i) => i.arbitrage_direction === '外转中').length;
    const outCount = items.filter((i) => i.arbitrage_direction === '中转外').length;
    const easyCount = items.filter((i) => Number(i.mvp_difficulty) <= 2).length;

    els.statTotal.textContent = String(items.length);
    els.statRaw.textContent = `原始信号 ${report.total_raw_signals ?? '-'}`;
    els.statIn.textContent = String(inCount);
    els.statOut.textContent = String(outCount);
    els.statEasy.textContent = String(easyCount);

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
      if (state.sortBy === 'difficulty_asc') {
        return (a.mvp_difficulty - b.mvp_difficulty) || ((b.signal_score || 0) - (a.signal_score || 0));
      }
      if (state.sortBy === 'difficulty_desc') {
        return (b.mvp_difficulty - a.mvp_difficulty) || ((b.signal_score || 0) - (a.signal_score || 0));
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

  async function loadReport(dateOrLatest) {
    els.statusBox.textContent = '正在加载雷达数据...';
    els.statusBox.classList.remove('hidden');
    els.cardsGrid.innerHTML = '';

    const filename = dateOrLatest === 'latest' ? 'latest.json' : `${dateOrLatest}.json`;
    try {
      const report = await fetchJsonWithFallback(filename);
      state.report = report;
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
    // Bind filter events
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

    // Load available dates manifest first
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
