"""Dashboard V16 — Operational Live Market Data & Dynamic Date Selector UI (Sprint 49.2).

Provides:
- Data Source Selector: Güncel Piyasa Arşivi (default) vs Sabit Bilimsel Araştırma Arşivi.
- Dynamic Year & Month Selectors per timeframe (auto-detects Dec 2026, Jan 2027, future years).
- Separate Current BTCUSDT Spot Price ticker (10s shared server cache).
- Compact Freshness Status Strip (CURRENT / DELAYED / STALE / NOT_AVAILABLE).
- Bounded, deduplicated automatic chart refresh that preserves historical user selections.
- Explicit "Rejim bilgisi mevcut değil" label for unverified operational timestamps.
"""

from __future__ import annotations


def render_operational_market_styles() -> str:
    return """
    /* SPRINT 49.2 — OPERATIONAL MARKET ARCHIVE & LIVE TICKER PANEL */
    .op-panel {
      background: #0f172a;
      border: 1px solid #334155;
      border-left: 4px solid #10b981;
      border-radius: 10px;
      padding: 16px 18px;
      margin-bottom: 18px;
    }
    .op-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 10px;
      margin-bottom: 12px;
    }
    .op-controls {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      align-items: flex-end;
      margin-bottom: 12px;
    }
    .op-field {
      display: flex;
      flex-direction: column;
      gap: 4px;
      min-width: 145px;
    }
    .op-field label {
      font-size: 11px;
      color: #94a3b8;
      font-weight: 600;
      text-transform: uppercase;
    }
    .op-field select {
      background: #1e293b;
      color: #f8fafc;
      border: 1px solid #475569;
      border-radius: 6px;
      padding: 7px 10px;
      font-size: 12.5px;
    }
    .op-status-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
      gap: 10px;
      margin-bottom: 12px;
    }
    .op-stat-box {
      background: #111827;
      border: 1px solid #1e293b;
      border-radius: 8px;
      padding: 9px 12px;
    }
    .op-stat-lbl { font-size: 10.5px; color: #94a3b8; text-transform: uppercase; }
    .op-stat-val { font-size: 13px; font-weight: 700; color: #f8fafc; margin-top: 2px; word-break: break-word; }
    .op-stat-sub { font-size: 10.5px; color: #94a3b8; margin-top: 2px; }
    .op-chart-box {
      background: #0b1120;
      border: 1px solid #1e293b;
      border-radius: 8px;
      padding: 12px;
    }
    .op-badge {
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 700;
    }
    .op-badge-ok { background: rgba(16,185,129,0.18); color: #34d399; border: 1px solid rgba(16,185,129,0.4); }
    .op-badge-warn { background: rgba(245,158,11,0.18); color: #fbbf24; border: 1px solid rgba(245,158,11,0.4); }
    .op-badge-err { background: rgba(239,68,68,0.18); color: #f87171; border: 1px solid rgba(239,68,68,0.4); }
    .op-badge-muted { background: rgba(148,163,184,0.16); color: #cbd5e1; border: 1px solid rgba(148,163,184,0.35); }
    """


def render_operational_market_html() -> str:
    return """
      <!-- SPRINT 49.2 — OPERATIONAL MARKET DATA & DYNAMIC DATE SELECTOR PANEL -->
      <div id="operational-market-panel" class="op-panel" aria-label="Güncel Piyasa Arşivi Paneli">
        <div class="op-header">
          <div>
            <div style="font-size:11px;font-weight:700;color:#34d399;letter-spacing:0.4px;">OTOMATİK PİYASA VERİSİ &amp; ARŞİV SEÇİCİ</div>
            <div style="font-size:15px;font-weight:700;color:#f8fafc;margin-top:2px;">BTCUSDT Spot — Güncel Operasyonel Arşiv &amp; Sabit Bilimsel Arşiv</div>
          </div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            <span id="op-freshness-badge" class="op-badge op-badge-muted">Yükleniyor...</span>
            <button id="op-go-latest-btn" class="btn btn-primary" type="button" onclick="opGoToLatest()">Güncel Veriye Git</button>
          </div>
        </div>

        <div class="op-controls">
          <div class="op-field" style="min-width:260px;">
            <label for="op-data-source-select">Veri Arşivi</label>
            <select id="op-data-source-select" onchange="opOnSourceOrIntervalChange()">
              <option value="operational" selected>Güncel Piyasa Arşivi (Otomatik Güncellenir)</option>
              <option value="frozen">Sabit Bilimsel Araştırma Arşivi (Değişmez Veri Seti)</option>
            </select>
          </div>
          <div class="op-field" style="min-width:110px;">
            <label for="op-interval-select">Zaman Dilimi</label>
            <select id="op-interval-select" onchange="opOnSourceOrIntervalChange()">
              <option value="5m">5m</option>
              <option value="15m">15m</option>
              <option value="1h" selected>1h</option>
              <option value="4h">4h</option>
              <option value="1d">1d</option>
            </select>
          </div>
          <div class="op-field" style="min-width:110px;">
            <label for="op-year-select">Yıl</label>
            <select id="op-year-select" onchange="opOnYearChange()"></select>
          </div>
          <div class="op-field" style="min-width:210px;">
            <label for="op-month-select">Ay &amp; Doğrulama Durumu</label>
            <select id="op-month-select" onchange="opOnMonthChange()"></select>
          </div>
        </div>

        <div id="op-status-strip" class="op-status-grid">
          <div class="op-stat-box"><div class="op-stat-lbl">Veri Kaynağı</div><div class="op-stat-val">Binance Spot</div><div class="op-stat-sub" id="op-dataset-id">—</div></div>
          <div class="op-stat-box"><div class="op-stat-lbl">Anlık BTCUSDT Fiyatı (Ticker)</div><div class="op-stat-val" id="op-ticker-price">—</div><div class="op-stat-sub" id="op-ticker-meta">Son kapanan mumdan ayrıdır</div></div>
          <div class="op-stat-box"><div class="op-stat-lbl">Son Kapanan Mum</div><div class="op-stat-val" id="op-latest-candle">—</div><div class="op-stat-sub" id="op-latest-candle-tr">—</div></div>
          <div class="op-stat-box"><div class="op-stat-lbl">Son Veri Güncellemesi</div><div class="op-stat-val" id="op-last-refresh">—</div><div class="op-stat-sub" id="op-data-lag">Veri Gecikmesi: —</div></div>
          <div class="op-stat-box"><div class="op-stat-lbl">Otomatik Güncelleme &amp; Rejim</div><div class="op-stat-val" id="op-auto-status">—</div><div class="op-stat-sub" id="op-regime-safety">Rejim bilgisi mevcut değil</div></div>
        </div>

        <div class="op-chart-box">
          <div id="op-chart-meta" style="font-size:11.5px;color:#94a3b8;margin-bottom:6px;">Grafik verisi yükleniyor...</div>
          <div id="op-chart-svg"></div>
        </div>
      </div>
    """


def render_operational_market_scripts() -> str:
    return """
    // =========================================================================
    // SPRINT 49.2 — OPERATIONAL MARKET ARCHIVE, DYNAMIC DATES & AUTO-REFRESH
    // =========================================================================
    window.__opState = {
      source: "operational",
      interval: "1h",
      selectedYear: null,
      selectedMonth: null,
      userPinnedHistorical: false,
      lastStatusMeta: null,
      lastLatestCandleUtc: null,
      inFlightStatus: null,
      inFlightTicker: null,
      pollTimer: null
    };

    function opFormatLag(sec) {
      if (sec === null || sec === undefined) return "Veri Mevcut Değil";
      if (sec < 60) return sec + " sn";
      if (sec < 3600) return Math.floor(sec / 60) + " dk";
      return Math.floor(sec / 3600) + " sa " + Math.floor((sec % 3600) / 60) + " dk";
    }

    function opRenderSvgChart(candles, monthLabel, datasetLabel) {
      const box = document.getElementById("op-chart-svg");
      const meta = document.getElementById("op-chart-meta");
      if (!box || !meta) return;
      if (!candles || !candles.length) {
        meta.textContent = "Seçilen arşiv/ay için doğrulanmış mum verisi mevcut değil (NOT_AVAILABLE).";
        box.innerHTML = '<div style="padding:24px;text-align:center;color:#94a3b8;font-size:12.5px;">Veri Mevcut Değil</div>';
        return;
      }
      const closes = candles.map(c => c.close);
      const minP = Math.min(...closes), maxP = Math.max(...closes);
      const span = Math.max(maxP - minP, 1e-6);
      const w = 860, h = 190, padL = 64, padR = 16, padT = 14, padB = 24;
      const plotW = w - padL - padR, plotH = h - padT - padB;
      const pts = candles.map((c, idx) => {
        const x = padL + (candles.length > 1 ? (idx / (candles.length - 1)) * plotW : plotW / 2);
        const y = padT + (1 - (c.close - minP) / span) * plotH;
        return x.toFixed(1) + "," + y.toFixed(1);
      }).join(" ");
      const last = candles[candles.length - 1];
      const first = candles[0];
      meta.textContent = datasetLabel + " • " + monthLabel + " • Gösterilen Mum: " + candles.length + " • Son Kapanış: $" + last.close.toLocaleString("en-US", {minimumFractionDigits:2, maximumFractionDigits:2}) + " (" + last.timestamp_utc + ") • Rejim: Rejim bilgisi mevcut değil";
      box.innerHTML = `
        <svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;max-height:200px;" role="img" aria-label="BTCUSDT Operasyonel Fiyat Grafiği">
          <line x1="${padL}" y1="${padT}" x2="${w - padR}" y2="${padT}" stroke="#1e293b" stroke-dasharray="3 3"></line>
          <line x1="${padL}" y1="${padT + plotH}" x2="${w - padR}" y2="${padT + plotH}" stroke="#1e293b"></line>
          <text x="${padL - 6}" y="${padT + 4}" text-anchor="end" fill="#94a3b8" font-size="10.5">$${maxP.toFixed(0)}</text>
          <text x="${padL - 6}" y="${padT + plotH + 4}" text-anchor="end" fill="#94a3b8" font-size="10.5">$${minP.toFixed(0)}</text>
          <text x="${padL}" y="${h - 6}" fill="#94a3b8" font-size="10">${first.timestamp_utc}</text>
          <text x="${w - padR}" y="${h - 6}" text-anchor="end" fill="#94a3b8" font-size="10">${last.timestamp_utc}</text>
          <polyline fill="none" stroke="#38bdf8" stroke-width="2" points="${pts}"></polyline>
        </svg>
      `;
    }

    function opPopulateYearMonthSelectors(meta, preserveSelection) {
      const ySel = document.getElementById("op-year-select");
      const mSel = document.getElementById("op-month-select");
      if (!ySel || !mSel) return;
      const years = meta.years || [];
      const months = meta.months || [];
      if (!years.length || !months.length) {
        ySel.innerHTML = '<option value="">Veri Yok</option>';
        mSel.innerHTML = '<option value="">VERİ MEVCUT DEĞİL</option>';
        window.__opState.selectedYear = null;
        window.__opState.selectedMonth = null;
        return;
      }
      const prevYear = preserveSelection ? window.__opState.selectedYear : null;
      const prevMonth = preserveSelection ? window.__opState.selectedMonth : null;

      ySel.innerHTML = years.map(y => `<option value="${y}">${y}</option>`).join("");
      const chosenYear = (prevYear && years.includes(Number(prevYear))) ? Number(prevYear) : years[0];
      ySel.value = String(chosenYear);
      window.__opState.selectedYear = chosenYear;

      const yearMonths = months.filter(m => m.year === chosenYear).reverse();
      mSel.innerHTML = yearMonths.map(m =>
        `<option value="${m.month}">${m.month} — ${m.status_label_tr} (${m.candle_count}/${m.expected_candles})</option>`
      ).join("");
      const hasPrevM = prevMonth && yearMonths.some(m => m.month === prevMonth);
      const chosenMonth = hasPrevM ? prevMonth : yearMonths[0].month;
      mSel.value = chosenMonth;
      window.__opState.selectedMonth = chosenMonth;
    }

    function opUpdateStatusStrip(meta) {
      const badge = document.getElementById("op-freshness-badge");
      const dsId = document.getElementById("op-dataset-id");
      const lc = document.getElementById("op-latest-candle");
      const lctr = document.getElementById("op-latest-candle-tr");
      const lr = document.getElementById("op-last-refresh");
      const lag = document.getElementById("op-data-lag");
      const autoSt = document.getElementById("op-auto-status");
      if (!meta) return;

      const f = meta.freshness_status || "NOT_AVAILABLE";
      if (badge) {
        badge.textContent = f;
        badge.className = "op-badge " + (f === "CURRENT" ? "op-badge-ok" : (f === "DELAYED" || f === "FROZEN_IMMUTABLE_SNAPSHOT" ? "op-badge-warn" : "op-badge-err"));
      }
      if (dsId) dsId.textContent = meta.dataset_identity + (meta.coverage ? " (" + meta.coverage.earliest_month + " → " + meta.coverage.latest_month + ", " + meta.coverage.total_months + " ay)" : "");
      if (lc) lc.textContent = meta.latest_closed_candle_utc || "Veri Mevcut Değil";
      if (lctr) lctr.textContent = meta.latest_closed_candle_tr || "—";
      if (lr) lr.textContent = meta.last_successful_refresh_utc || "Veri Mevcut Değil";
      if (lag) lag.textContent = "Veri Gecikmesi: " + opFormatLag(meta.data_lag_seconds);
      if (autoSt) {
        const stMap = { ACTIVE: "Aktif", ERROR: "Sorun Var", STALE: "Gecikmeli / Sorun Var", FROZEN_STATIC: "Sabit Bilimsel Arşiv", NOT_AVAILABLE: "Mevcut Değil" };
        autoSt.textContent = stMap[meta.auto_refresh_status] || meta.auto_refresh_status;
      }
    }

    async function opFetchTicker() {
      if (window.__opState.inFlightTicker) return window.__opState.inFlightTicker;
      window.__opState.inFlightTicker = fetch("/api/v1/product/operational-market/ticker")
        .then(r => r.json())
        .then(t => {
          const el = document.getElementById("op-ticker-price");
          const sub = document.getElementById("op-ticker-meta");
          if (el) {
            el.textContent = (t && t.price !== null && t.price !== undefined)
              ? "$" + Number(t.price).toLocaleString("en-US", {minimumFractionDigits:2, maximumFractionDigits:2}) + " (" + t.freshness_status + ")"
              : "Veri Mevcut Değil";
          }
          if (sub && t) {
            sub.textContent = (t.observation_timestamp_utc || "—") + " • " + (t.source || "Binance Spot");
          }
        })
        .catch(() => {})
        .finally(() => { window.__opState.inFlightTicker = null; });
      return window.__opState.inFlightTicker;
    }

    async function opLoadCandlesForSelected() {
      const st = window.__opState;
      if (!st.selectedMonth) {
        opRenderSvgChart([], "—", st.source);
        return;
      }
      const url = `/api/v1/product/operational-market/candles?source=${encodeURIComponent(st.source)}&interval=${encodeURIComponent(st.interval)}&month=${encodeURIComponent(st.selectedMonth)}&limit=300`;
      const data = await fetch(url).then(r => r.json()).catch(() => null);
      if (data && data.availability_status === "AVAILABLE") {
        opRenderSvgChart(data.candles, data.month, data.dataset_label_tr || data.dataset_identity);
      } else {
        opRenderSvgChart([], st.selectedMonth, st.source);
      }
    }

    async function opRefreshStatus(preserveSelection) {
      if (window.__opState.inFlightStatus) return window.__opState.inFlightStatus;
      const st = window.__opState;
      const url = `/api/v1/product/operational-market/status?source=${encodeURIComponent(st.source)}&interval=${encodeURIComponent(st.interval)}`;
      st.inFlightStatus = fetch(url)
        .then(r => r.json())
        .then(async meta => {
          const prevLatest = st.lastLatestCandleUtc;
          st.lastStatusMeta = meta;
          st.lastLatestCandleUtc = meta.latest_closed_candle_utc;
          opUpdateStatusStrip(meta);

          const shouldPreserve = Boolean(preserveSelection && st.userPinnedHistorical);
          opPopulateYearMonthSelectors(meta, shouldPreserve);

          if (!preserveSelection || !prevLatest || prevLatest !== meta.latest_closed_candle_utc) {
            if (!shouldPreserve) {
              await opLoadCandlesForSelected();
            }
          }
        })
        .catch(() => {})
        .finally(() => { st.inFlightStatus = null; });
      return st.inFlightStatus;
    }

    function opOnSourceOrIntervalChange() {
      const srcEl = document.getElementById("op-data-source-select");
      const ivEl = document.getElementById("op-interval-select");
      window.__opState.source = srcEl ? srcEl.value : "operational";
      window.__opState.interval = ivEl ? ivEl.value : "1h";
      window.__opState.userPinnedHistorical = false;
      opRefreshStatus(false);
    }

    function opOnYearChange() {
      const ySel = document.getElementById("op-year-select");
      const meta = window.__opState.lastStatusMeta;
      if (!ySel || !meta) return;
      window.__opState.selectedYear = Number(ySel.value);
      window.__opState.userPinnedHistorical = true;
      opPopulateYearMonthSelectors(meta, true);
      opLoadCandlesForSelected();
    }

    function opOnMonthChange() {
      const mSel = document.getElementById("op-month-select");
      const meta = window.__opState.lastStatusMeta;
      if (!mSel) return;
      window.__opState.selectedMonth = mSel.value;
      window.__opState.userPinnedHistorical = Boolean(meta && mSel.value !== meta.latest_month);
      opLoadCandlesForSelected();
    }

    function opGoToLatest() {
      const srcEl = document.getElementById("op-data-source-select");
      if (srcEl) srcEl.value = "operational";
      window.__opState.source = "operational";
      window.__opState.userPinnedHistorical = false;
      opRefreshStatus(false);
    }

    (function initOperationalMarketPanel() {
      window.addEventListener("DOMContentLoaded", function() {
        opRefreshStatus(false);
        opFetchTicker();
        if (!window.__opState.pollTimer) {
          window.__opState.pollTimer = setInterval(function() {
            const ov = document.getElementById("module-overview");
            if (!ov || !ov.classList.contains("active")) return; // Pause when module inactive
            opRefreshStatus(true);
            opFetchTicker();
          }, 15000);
        }
      });
    })();
    """
