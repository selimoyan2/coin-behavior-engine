"""Dashboard V16 — Shared IANA Timezone Engine, Compact Operational Status Strip & Auto-Refresh (Sprint 49.4 + 49.6).

Sprint 49.6 Enhancements:
- Shared frontend IANA timezone engine (`window.CBETimezone`) using `Intl.DateTimeFormat`
  with explicit `timeZone` option ONLY (zero browser-TZ assumptions, zero manual +3h arithmetic).
- Default display timezone: `Europe/Istanbul` (`tr-TR`, `TSİ (UTC+3)`), persisted in `localStorage`.
- Optional switch to `UTC` via Global Timezone Selector (`#global-tz-select`) with immediate
  synchronized re-render across header, live clock, operational strip, candlestick chart,
  time-slot filters, and V16 Research Calendar.
- Live Global Header clock (`#hdr-live-clock`) ticked locally from cached server-time offset
  (ZERO 1-second network requests).
- Distinguishes candle open time and exclusive end boundary (`29.12.2026 02:00 – 03:00 TSİ`)
  while preserving UTC provenance cleanly.
"""

from __future__ import annotations


def render_operational_market_styles() -> str:
    return """
    /* SPRINT 49.4 + 49.6 — COMPACT INTEGRATED OPERATIONAL STATUS STRIP & GLOBAL TZ SELECTOR */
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
      grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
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
    .tz-select-pill {
      background: #0f172a;
      color: #e2e8f0;
      border: 1px solid #0284c7;
      border-radius: 6px;
      padding: 4px 8px;
      font-size: 11px;
      font-weight: 600;
      cursor: pointer;
    }
    .tz-clock-pill {
      background: #0f172a;
      color: #7dd3fc;
      border: 1px solid #0369a1;
    }
    """


def render_operational_market_html() -> str:
    return """
        <!-- SPRINT 49.4 + 49.6 — COMPACT INTEGRATED OPERATIONAL STATUS STRIP (NO DUPLICATE CHART) -->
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
              <div class="op-stat-lbl">Son Kapanan Mum (Açılış – Kapanış)</div>
              <div class="op-stat-val" id="op-latest-candle">—</div>
              <div class="op-stat-sub" id="op-latest-candle-tr">—</div>
            </div>
            <div class="op-stat-box">
              <div class="op-stat-lbl">Son Arşiv Yenilemesi</div>
              <div class="op-stat-val" id="op-last-refresh">—</div>
              <div class="op-stat-sub" id="op-refresh-age">Arşiv Yenileme Yaşı: —</div>
            </div>
            <div class="op-stat-box">
              <div class="op-stat-lbl">Otomatik Güncelleme &amp; Eksik Mum</div>
              <div class="op-stat-val" id="op-auto-status">—</div>
              <div class="op-stat-sub" id="op-data-lag">Eksik Mum: —</div>
            </div>
          </div>
        </div>
    """


def render_operational_market_scripts() -> str:
    return """
    // =========================================================================
    // SPRINT 49.6 — SHARED IANA TIMEZONE ENGINE (Europe/Istanbul DEFAULT + UTC)
    // Uses Intl.DateTimeFormat with explicit timeZone ONLY (never manual +3h)
    // =========================================================================
    window.CBETimezone = (function() {
      const STORAGE_KEY = "cbe_display_timezone";
      const DEFAULT_TZ = "Europe/Istanbul";
      const SUPPORTED = ["Europe/Istanbul", "UTC"];
      let serverOffsetMs = 0;
      let hasServerOffset = false;

      function normalize(tz) {
        if (!tz) return DEFAULT_TZ;
        const s = String(tz).trim();
        if (s.toUpperCase() === "UTC" || s.toUpperCase() === "ETC/UTC") return "UTC";
        if (s === "Europe/Istanbul" || s.toUpperCase() === "EUROPE/ISTANBUL") return "Europe/Istanbul";
        return DEFAULT_TZ;
      }

      function getTz() {
        try {
          const saved = window.localStorage.getItem(STORAGE_KEY);
          return saved ? normalize(saved) : DEFAULT_TZ;
        } catch (e) {
          return DEFAULT_TZ;
        }
      }

      function setTz(tz) {
        const norm = normalize(tz);
        try { window.localStorage.setItem(STORAGE_KEY, norm); } catch (e) {}
        return norm;
      }

      function toDate(isoOrMs) {
        if (isoOrMs === null || isoOrMs === undefined || isoOrMs === "") return null;
        if (isoOrMs instanceof Date) return Number.isNaN(isoOrMs.getTime()) ? null : isoOrMs;
        if (typeof isoOrMs === "number") {
          const ms = Math.abs(isoOrMs) > 1e11 ? isoOrMs : isoOrMs * 1000;
          const d = new Date(ms);
          return Number.isNaN(d.getTime()) ? null : d;
        }
        const d = new Date(String(isoOrMs));
        return Number.isNaN(d.getTime()) ? null : d;
      }

      function getParts(d, tz) {
        const fmt = new Intl.DateTimeFormat("tr-TR", {
          timeZone: tz,
          year: "numeric",
          month: "2-digit",
          day: "2-digit",
          hour: "2-digit",
          minute: "2-digit",
          second: "2-digit",
          hourCycle: "h23"
        });
        const out = {};
        fmt.formatToParts(d).forEach(p => { if (p.type !== "literal") out[p.type] = p.value; });
        return out;
      }

      function getShortAbbr(tz) {
        return normalize(tz) === "UTC" ? "UTC" : "TSİ";
      }

      function getHeaderLabel(tz) {
        return normalize(tz) === "UTC" ? "UTC (Coordinated Universal Time)" : "Türkiye — İstanbul (UTC+3)";
      }

      function formatTimestamp(isoOrMs, opts) {
        const d = toDate(isoOrMs);
        if (!d) return "Veri Mevcut Değil";
        const o = opts || {};
        const tz = normalize(o.tz || getTz());
        const includeSeconds = o.includeSeconds !== false;
        const p = getParts(d, tz);
        const timeStr = includeSeconds ? `${p.hour}:${p.minute}:${p.second}` : `${p.hour}:${p.minute}`;
        if (tz === "UTC") {
          return `${p.year}-${p.month}-${p.day} ${timeStr} UTC`;
        }
        return `${p.day}.${p.month}.${p.year} ${timeStr} TSİ`;
      }

      function formatAxisLabel(isoOrMs, interval, tzOverride) {
        const d = toDate(isoOrMs);
        if (!d) return "";
        const tz = normalize(tzOverride || getTz());
        const p = getParts(d, tz);
        if (interval === "1d") {
          return tz === "UTC" ? `${p.year}-${p.month}-${p.day}` : `${p.day}.${p.month}.${p.year}`;
        }
        return tz === "UTC" ? `${p.month}-${p.day} ${p.hour}:${p.minute}` : `${p.day}.${p.month} ${p.hour}:${p.minute}`;
      }

      function intervalToMs(interval) {
        return ({ "5m": 300000, "15m": 900000, "1h": 3600000, "4h": 14400000, "1d": 86400000 }[interval] || 3600000);
      }

      function formatCandleRange(openIsoOrMs, interval, tzOverride) {
        const dOpen = toDate(openIsoOrMs);
        if (!dOpen) return "Veri Mevcut Değil";
        const tz = normalize(tzOverride || getTz());
        const dEnd = new Date(dOpen.getTime() + intervalToMs(interval));
        const p1 = getParts(dOpen, tz);
        const p2 = getParts(dEnd, tz);
        const sameDay = (p1.year === p2.year && p1.month === p2.month && p1.day === p2.day);
        if (tz === "UTC") {
          return sameDay
            ? `${p1.year}-${p1.month}-${p1.day} ${p1.hour}:${p1.minute} – ${p2.hour}:${p2.minute} UTC`
            : `${p1.year}-${p1.month}-${p1.day} ${p1.hour}:${p1.minute} – ${p2.year}-${p2.month}-${p2.day} ${p2.hour}:${p2.minute} UTC`;
        }
        return sameDay
          ? `${p1.day}.${p1.month}.${p1.year} ${p1.hour}:${p1.minute} – ${p2.hour}:${p2.minute} TSİ`
          : `${p1.day}.${p1.month}.${p1.year} ${p1.hour}:${p1.minute} – ${p2.day}.${p2.month}.${p2.year} ${p2.hour}:${p2.minute} TSİ`;
      }

      function syncServerTime(serverTimeUtc) {
        const d = toDate(serverTimeUtc);
        if (!d) return;
        serverOffsetMs = d.getTime() - Date.now();
        hasServerOffset = true;
      }

      function nowDate() {
        return new Date(Date.now() + (hasServerOffset ? serverOffsetMs : 0));
      }

      function updateHeaderClock() {
        const tz = getTz();
        const lblEl = document.getElementById("hdr-tz-label");
        const clkEl = document.getElementById("hdr-live-clock");
        if (lblEl) lblEl.textContent = getHeaderLabel(tz);
        if (clkEl) clkEl.textContent = formatTimestamp(nowDate(), { tz, includeSeconds: true });
      }

      function updateSlotDropdownLabels() {
        const abbr = getShortAbbr(getTz());
        const slotLabels = {
          "00-06": `00:00 - 06:00 ${abbr}`,
          "06-12": `06:00 - 12:00 ${abbr}`,
          "12-18": `12:00 - 18:00 ${abbr}`,
          "18-24": `18:00 - 24:00 ${abbr}`
        };
        ["candle-slot-select", "candle-slot-select-2"].forEach(id => {
          const sel = document.getElementById(id);
          if (!sel) return;
          Array.from(sel.options).forEach(opt => {
            if (slotLabels[opt.value]) opt.textContent = slotLabels[opt.value];
          });
        });
      }

      function refreshHeaderCandlePills() {
        const tz = getTz();
        document.querySelectorAll(".dyn-op-latest-candle").forEach(el => {
          const rawUtc = el.getAttribute("data-utc");
          if (rawUtc) el.textContent = formatTimestamp(rawUtc, { tz, includeSeconds: false });
        });
        document.querySelectorAll(".dyn-latest-candle").forEach(el => {
          const rawUtc = el.getAttribute("data-utc") || "2026-11-15T21:15:00Z";
          el.textContent = formatTimestamp(rawUtc, { tz, includeSeconds: false });
        });
      }

      return {
        DEFAULT_TZ,
        SUPPORTED,
        getTz,
        setTz,
        getShortAbbr,
        getHeaderLabel,
        formatTimestamp,
        formatAxisLabel,
        formatCandleRange,
        syncServerTime,
        nowDate,
        updateHeaderClock,
        updateSlotDropdownLabels,
        refreshHeaderCandlePills
      };
    })();

    // =========================================================================
    // SPRINT 49.4 + 49.6 — UNIFIED CHART LIVE STATUS STRIP & DEDUPLICATED POLL
    // =========================================================================
    window.__opUnifiedPoll = {
      inFlightStatus: null,
      inFlightTicker: null,
      lastOpLatestUtc: null,
      lastStatusMeta: null,
      lastTickerData: null,
      pollTimer: null,
      clockTimer: null
    };

    function opFormatDurationSec(sec) {
      if (sec === null || sec === undefined) return "Veri Mevcut Değil";
      if (sec === 0) return "0 sn (Güncel)";
      if (sec < 60) return sec + " sn";
      if (sec < 3600) return Math.floor(sec / 60) + " dk " + (sec % 60) + " sn";
      return Math.floor(sec / 3600) + " sa " + Math.floor((sec % 3600) / 60) + " dk";
    }

    function opRenderTicker(t) {
      if (!t) return;
      window.__opUnifiedPoll.lastTickerData = t;
      if (t.server_time_utc) window.CBETimezone.syncServerTime(t.server_time_utc);
      const el = document.getElementById("op-ticker-price");
      const sub = document.getElementById("op-ticker-meta");
      if (el) {
        el.textContent = (t.price !== null && t.price !== undefined)
          ? "$" + Number(t.price).toLocaleString("en-US", {minimumFractionDigits:2, maximumFractionDigits:2}) + " (" + t.freshness_status + ")"
          : "Veri Mevcut Değil";
      }
      if (sub) {
        const obsFmt = t.observation_timestamp_utc
          ? window.CBETimezone.formatTimestamp(t.observation_timestamp_utc, { includeSeconds: true })
          : "—";
        sub.textContent = obsFmt + " • " + (t.source || "Binance Spot");
      }
    }

    function opUpdateUnifiedStrip(meta) {
      if (!meta) return;
      window.__opUnifiedPoll.lastStatusMeta = meta;
      if (meta.server_time_utc) window.CBETimezone.syncServerTime(meta.server_time_utc);

      const tz = window.CBETimezone.getTz();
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
          ? ` (${meta.coverage.earliest_month} → ${meta.coverage.local_latest_month || meta.coverage.latest_month}, ${meta.coverage.total_months} ay)`
          : "";
        dsId.textContent = (meta.dataset_identity || "—") + covTxt;
      }

      const openUtc = meta.latest_closed_candle_open_utc || meta.latest_closed_candle_utc;
      const iv = meta.interval || (typeof candleInterval !== "undefined" ? candleInterval : "1h");
      if (lc) {
        lc.textContent = openUtc
          ? window.CBETimezone.formatCandleRange(openUtc, iv, tz)
          : "Veri Mevcut Değil";
      }
      if (lctr) {
        const endUtc = meta.latest_closed_candle_exclusive_end_utc || meta.latest_closed_candle_close_utc;
        lctr.textContent = openUtc
          ? (tz === "UTC"
              ? `İstanbul: ${window.CBETimezone.formatCandleRange(openUtc, iv, "Europe/Istanbul")}`
              : `UTC Referans: ${openUtc}${endUtc ? " → " + endUtc : ""}`)
          : "—";
      }
      if (lr) {
        lr.textContent = meta.last_successful_refresh_utc
          ? window.CBETimezone.formatTimestamp(meta.last_successful_refresh_utc, { tz, includeSeconds: true })
          : "Veri Mevcut Değil";
      }
      if (rAge) rAge.textContent = "Arşiv Yenileme Yaşı: " + opFormatDurationSec(meta.archive_refresh_age_seconds);
      if (lag) {
        const missCnt = meta.missing_closed_candles_count;
        const missTxt = (missCnt !== null && missCnt !== undefined) ? `${missCnt} eksik mum` : "Veri Mevcut Değil";
        lag.textContent = `Eksik Mum: ${missTxt} • Gecikme: ${opFormatDurationSec(meta.missing_candle_delay_seconds)}`;
      }
      if (autoSt) {
        const cad = meta.cadence_minutes ? `Her ${meta.cadence_minutes} dakika` : "Otomatik";
        const stMap = {
          ACTIVE: `Aktif — ${cad}`,
          ERROR: "Sorun Var",
          STALE: "Gecikmeli / Sorun Var",
          FROZEN_STATIC: "Sabit Bilimsel Arşiv",
          NOT_AVAILABLE: "Mevcut Değil"
        };
        autoSt.textContent = stMap[meta.auto_refresh_status] || meta.auto_refresh_status || "—";
      }

      // Keep global header operational latest candle synchronized in selected timezone
      if (meta.source === "operational" && openUtc) {
        document.querySelectorAll(".dyn-op-latest-candle").forEach(el => {
          el.setAttribute("data-utc", openUtc);
          el.textContent = window.CBETimezone.formatTimestamp(openUtc, { tz, includeSeconds: false });
        });
      }
    }

    async function opFetchTicker() {
      if (window.__opUnifiedPoll.inFlightTicker) return window.__opUnifiedPoll.inFlightTicker;
      const tz = window.CBETimezone.getTz();
      window.__opUnifiedPoll.inFlightTicker = fetch(`/api/v1/product/operational-market/ticker?tz=${encodeURIComponent(tz)}`)
        .then(r => r.json())
        .then(t => opRenderTicker(t))
        .catch(() => {})
        .finally(() => { window.__opUnifiedPoll.inFlightTicker = null; });
      return window.__opUnifiedPoll.inFlightTicker;
    }

    async function opSyncUnifiedStatus(isAutoPoll) {
      if (window.__opUnifiedPoll.inFlightStatus) return window.__opUnifiedPoll.inFlightStatus;
      const src = (typeof candleSource !== "undefined" && candleSource) ? candleSource : "operational";
      const iv = (typeof candleInterval !== "undefined" && candleInterval) ? candleInterval : "1h";
      const tz = window.CBETimezone.getTz();
      const url = `/api/v1/product/operational-market/status?source=${encodeURIComponent(src)}&interval=${encodeURIComponent(iv)}&tz=${encodeURIComponent(tz)}`;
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

    async function setGlobalDisplayTimezone(tz) {
      const norm = window.CBETimezone.setTz(tz);
      const sel = document.getElementById("global-tz-select");
      if (sel) sel.value = norm;
      window.CBETimezone.updateHeaderClock();
      window.CBETimezone.updateSlotDropdownLabels();
      window.CBETimezone.refreshHeaderCandlePills();

      if (window.__opUnifiedPoll.lastStatusMeta) {
        opUpdateUnifiedStrip(window.__opUnifiedPoll.lastStatusMeta);
      }
      if (window.__opUnifiedPoll.lastTickerData) {
        opRenderTicker(window.__opUnifiedPoll.lastTickerData);
      }
      if (typeof renderV16ProspectiveCenter === "function") {
        const prospSec = document.getElementById("module-prospective-research");
        if (prospSec && prospSec.classList.contains("active")) {
          renderV16ProspectiveCenter();
        }
      }

      // Refresh date boundaries and chart in newly selected timezone
      try {
        const src = (typeof candleSource !== "undefined" && candleSource) ? candleSource : "operational";
        const iv = (typeof candleInterval !== "undefined" && candleInterval) ? candleInterval : "1h";
        const res = await fetch(`/api/v1/product/available-dates?interval=${encodeURIComponent(iv)}&source=${encodeURIComponent(src)}&tz=${encodeURIComponent(norm)}`);
        if (res.ok && typeof applyAvailableDatesPayload === "function") {
          const dData = await res.json();
          const keepSel = (typeof candleFollowLatest !== "undefined") ? !candleFollowLatest : true;
          applyAvailableDatesPayload(dData, keepSel);
        }
      } catch (e) {}

      await opSyncUnifiedStatus(false);
      if (typeof loadHistoricalCandles === "function") {
        await loadHistoricalCandles();
      }
    }
    window.setGlobalDisplayTimezone = setGlobalDisplayTimezone;

    (function initUnifiedMarketPolling() {
      window.addEventListener("DOMContentLoaded", function() {
        const sel = document.getElementById("global-tz-select");
        if (sel) sel.value = window.CBETimezone.getTz();
        window.CBETimezone.updateHeaderClock();
        window.CBETimezone.updateSlotDropdownLabels();
        window.CBETimezone.refreshHeaderCandlePills();

        // Tick local clock every 1s using cached server offset (ZERO 1s network calls)
        if (!window.__opUnifiedPoll.clockTimer) {
          window.__opUnifiedPoll.clockTimer = setInterval(function() {
            window.CBETimezone.updateHeaderClock();
          }, 1000);
        }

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
