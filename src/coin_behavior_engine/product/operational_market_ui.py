"""Dashboard V16 — Compact Unified Operational Market Status Strip & Auto-Refresh (Sprint 49.4).

Replaces the redundant Sprint 49.2 standalone upper line chart with a compact live
operational status strip integrated directly inside the existing advanced candlestick
chart panel.

Provides:
- Current BTCUSDT Spot Price ticker (10s shared server cache, separate from closed candles).
- Latest closed candle open & close timestamps (UTC + TRT).
- Last successful archive refresh & refresh age (separate from missing-candle delay).
- Missing-candle delay relative to expected closed candle.
- Automatic update status & freshness badge (CURRENT / DELAYED / STALE / FROZEN / NOT_AVAILABLE).
- Bounded 15s deduplicated polling that updates the existing advanced candlestick chart
  without page reload when in latest-follow mode, and preserves historical user selections.
"""

from __future__ import annotations


def render_operational_market_styles() -> str:
    return """
    /* SPRINT 49.4 — COMPACT INTEGRATED OPERATIONAL STATUS STRIP INSIDE ADVANCED CHART */
    .op-compact-strip {
      background: #0b1220;
      border-bottom: 1px solid #1e293b;
      padding: 10px 14px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    .op-compact-top {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 8px;
    }
    .op-compact-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(165px, 1fr));
      gap: 8px;
    }
    .op-stat-box {
      background: #111827;
      border: 1px solid #1e293b;
      border-radius: 6px;
      padding: 7px 10px;
    }
    .op-stat-lbl { font-size: 10px; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.3px; }
    .op-stat-val { font-size: 12.5px; font-weight: 700; color: #f8fafc; margin-top: 2px; word-break: break-word; }
    .op-stat-sub { font-size: 10px; color: #94a3b8; margin-top: 2px; }
    .op-badge {
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 10.5px;
      font-weight: 700;
    }
    .op-badge-ok { background: rgba(16,185,129,0.18); color: #34d399; border: 1px solid rgba(16,185,129,0.4); }
    .op-badge-warn { background: rgba(245,158,11,0.18); color: #fbbf24; border: 1px solid rgba(245,158,11,0.4); }
    .op-badge-err { background: rgba(239,68,68,0.18); color: #f87171; border: 1px solid rgba(239,68,68,0.4); }
    .op-badge-muted { background: rgba(148,163,184,0.16); color: #cbd5e1; border: 1px solid rgba(148,163,184,0.35); }
    """


def render_operational_market_html() -> str:
    return """
        <!-- SPRINT 49.4 — COMPACT INTEGRATED OPERATIONAL STATUS STRIP (NO DUPLICATE CHART) -->
        <div id="unified-live-status-strip" class="op-compact-strip" aria-label="Birleşik Piyasa Durum Şeridi">
          <div class="op-compact-top">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <span style="font-size:11px;font-weight:700;color:#34d399;letter-spacing:0.4px;">BİRLEŞİK PİYASA GRAFİĞİ</span>
              <span id="op-freshness-badge" class="op-badge op-badge-muted">Yükleniyor...</span>
              <span id="op-dataset-id" style="font-size:11px;color:#94a3b8;">—</span>
            </div>
            <div style="font-size:11px;color:#94a3b8;" id="op-regime-policy-note">Doğrulanmamış canlı mumlarda rejim etiketi üretilmez</div>
          </div>
          <div class="op-compact-grid">
            <div class="op-stat-box">
              <div class="op-stat-lbl">Anlık BTCUSDT Spot Fiyatı</div>
              <div class="op-stat-val" id="op-ticker-price">—</div>
              <div class="op-stat-sub" id="op-ticker-meta">Son kapanan mumdan ayrıdır</div>
            </div>
            <div class="op-stat-box">
              <div class="op-stat-lbl">Son Kapanan Mum (Açılış / Kapanış)</div>
              <div class="op-stat-val" id="op-latest-candle">—</div>
              <div class="op-stat-sub" id="op-latest-candle-tr">—</div>
            </div>
            <div class="op-stat-box">
              <div class="op-stat-lbl">Son Arşiv Yenilemesi</div>
              <div class="op-stat-val" id="op-last-refresh">—</div>
              <div class="op-stat-sub" id="op-refresh-age">Yenileme Yaşı: —</div>
            </div>
            <div class="op-stat-box">
              <div class="op-stat-lbl">Eksik Mum Gecikmesi &amp; Otomatik Güncelleme</div>
              <div class="op-stat-val" id="op-auto-status">—</div>
              <div class="op-stat-sub" id="op-data-lag">Eksik Mum Gecikmesi: —</div>
            </div>
          </div>
        </div>
    """


def render_operational_market_scripts() -> str:
    return """
    // =========================================================================
    // SPRINT 49.4 — UNIFIED CHART LIVE STATUS STRIP & DEDUPLICATED AUTO-REFRESH
    // =========================================================================
    window.__opUnifiedPoll = {
      inFlightStatus: null,
      inFlightTicker: null,
      lastOpLatestUtc: null,
      pollTimer: null
    };

    function opFormatDurationSec(sec) {
      if (sec === null || sec === undefined) return "Veri Mevcut Değil";
      if (sec === 0) return "0 sn (Güncel)";
      if (sec < 60) return sec + " sn";
      if (sec < 3600) return Math.floor(sec / 60) + " dk " + (sec % 60) + " sn";
      return Math.floor(sec / 3600) + " sa " + Math.floor((sec % 3600) / 60) + " dk";
    }

    function opUpdateUnifiedStrip(meta) {
      if (!meta) return;
      const badge = document.getElementById("op-freshness-badge");
      const dsId = document.getElementById("op-dataset-id");
      const lc = document.getElementById("op-latest-candle");
      const lctr = document.getElementById("op-latest-candle-tr");
      const lr = document.getElementById("op-last-refresh");
      const rAge = document.getElementById("op-refresh-age");
      const lag = document.getElementById("op-data-lag");
      const autoSt = document.getElementById("op-auto-status");

      const f = meta.freshness_status || "NOT_AVAILABLE";
      if (badge) {
        badge.textContent = f;
        badge.className = "op-badge " + (f === "CURRENT" ? "op-badge-ok" : (f === "DELAYED" || f === "FROZEN_IMMUTABLE_SNAPSHOT" ? "op-badge-warn" : "op-badge-err"));
      }
      if (dsId) {
        const covTxt = meta.coverage && meta.coverage.earliest_month
          ? ` (${meta.coverage.earliest_month} → ${meta.coverage.latest_month}, ${meta.coverage.total_months} ay)`
          : "";
        dsId.textContent = (meta.dataset_identity || "—") + covTxt;
      }
      const openUtc = meta.latest_closed_candle_open_utc || meta.latest_closed_candle_utc;
      const closeUtc = meta.latest_closed_candle_close_utc;
      if (lc) {
        lc.textContent = openUtc
          ? (closeUtc ? `${openUtc} → ${closeUtc}` : openUtc)
          : "Veri Mevcut Değil";
      }
      if (lctr) lctr.textContent = meta.latest_closed_candle_tr || "—";
      if (lr) lr.textContent = meta.last_successful_refresh_utc || "Veri Mevcut Değil";
      if (rAge) rAge.textContent = "Arşiv Yenileme Yaşı: " + opFormatDurationSec(meta.archive_refresh_age_seconds);
      if (lag) {
        const missCnt = meta.missing_closed_candles_count;
        const missSuffix = (missCnt !== null && missCnt !== undefined) ? ` (${missCnt} eksik mum)` : "";
        lag.textContent = "Eksik Mum Gecikmesi: " + opFormatDurationSec(meta.missing_candle_delay_seconds) + missSuffix;
      }
      if (autoSt) {
        const stMap = {
          ACTIVE: "Aktif (Otomatik)",
          ERROR: "Sorun Var",
          STALE: "Gecikmeli / Sorun Var",
          FROZEN_STATIC: "Sabit Bilimsel Arşiv",
          NOT_AVAILABLE: "Mevcut Değil"
        };
        autoSt.textContent = stMap[meta.auto_refresh_status] || meta.auto_refresh_status || "—";
      }

      // Keep global header operational latest candle synchronized (separate from frozen archive cutoff)
      if (meta.source === "operational" && openUtc) {
        document.querySelectorAll(".dyn-op-latest-candle").forEach(el => {
          el.textContent = openUtc.replace("T", " ").replace("Z", " UTC");
        });
      }
    }

    async function opFetchTicker() {
      if (window.__opUnifiedPoll.inFlightTicker) return window.__opUnifiedPoll.inFlightTicker;
      window.__opUnifiedPoll.inFlightTicker = fetch("/api/v1/product/operational-market/ticker")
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
        .finally(() => { window.__opUnifiedPoll.inFlightTicker = null; });
      return window.__opUnifiedPoll.inFlightTicker;
    }

    async function opSyncUnifiedStatus(isAutoPoll) {
      if (window.__opUnifiedPoll.inFlightStatus) return window.__opUnifiedPoll.inFlightStatus;
      const src = (typeof candleSource !== "undefined" && candleSource) ? candleSource : "operational";
      const iv = (typeof candleInterval !== "undefined" && candleInterval) ? candleInterval : "1h";
      const url = `/api/v1/product/operational-market/status?source=${encodeURIComponent(src)}&interval=${encodeURIComponent(iv)}`;
      window.__opUnifiedPoll.inFlightStatus = fetch(url)
        .then(r => r.json())
        .then(async meta => {
          opUpdateUnifiedStrip(meta);
          if (src === "operational") {
            const newLatest = meta.latest_closed_candle_open_utc || meta.latest_closed_candle_utc;
            const prevLatest = window.__opUnifiedPoll.lastOpLatestUtc;
            window.__opUnifiedPoll.lastOpLatestUtc = newLatest;

            if (meta.months && meta.months.length && typeof applyAvailableDatesPayload === "function") {
              applyAvailableDatesPayload({
                available_months: meta.months.map(m => m.month),
                months_detail: meta.months,
                latest_month: meta.latest_month,
                latest_available_candle: newLatest ? { timestamp_utc: newLatest } : null
              }, isAutoPoll);
            }

            // Auto-advance chart ONLY when following latest operational candle and a new closed candle arrived
            if (isAutoPoll && newLatest && prevLatest && newLatest !== prevLatest && typeof candleFollowLatest !== "undefined" && candleFollowLatest) {
              if (meta.latest_month) {
                candleMonth = meta.latest_month;
                candleYear = meta.latest_month.split("-")[0];
                candleOffset = 0;
              }
              if (typeof populateYearDropdowns === "function") populateYearDropdowns();
              if (typeof populateMonthDropdowns === "function") populateMonthDropdowns();
              if (typeof loadHistoricalCandles === "function") await loadHistoricalCandles();
            }
          }
        })
        .catch(() => {})
        .finally(() => { window.__opUnifiedPoll.inFlightStatus = null; });
      return window.__opUnifiedPoll.inFlightStatus;
    }

    (function initUnifiedMarketPolling() {
      window.addEventListener("DOMContentLoaded", function() {
        opFetchTicker();
        opSyncUnifiedStatus(false);
        if (!window.__opUnifiedPoll.pollTimer) {
          window.__opUnifiedPoll.pollTimer = setInterval(function() {
            const ov = document.getElementById("module-overview");
            const bh = document.getElementById("module-behavior");
            const active = (ov && ov.classList.contains("active")) || (bh && bh.classList.contains("active"));
            if (!active) return; // Pause polling when chart modules are inactive
            opSyncUnifiedStatus(true);
            opFetchTicker();
          }, 15000);
        }
      });
    })();
    """
