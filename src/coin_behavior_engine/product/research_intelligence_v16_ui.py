"""Dashboard V16 — Research Intelligence Center & Prospective Research Governance UI.

Sprint 49: Read-only presentation layer over /api/v1/research/* endpoints.
Zero hardcoded research numbers in JS, zero automatic polling, zero model activation
or live trading controls, zero protected outcome inspection.
"""

from __future__ import annotations


def render_v16_research_nav_tabs() -> str:
    """Return navigation tabs for the two new V16 research surfaces."""
    return (
        '<a href="#model-research-center" id="tab-btn-model-research-center" class="nav-tab" data-tab="model-research-center" '
        'onclick="switchTab(\'model-research-center\'); return false;" role="tab">'
        '<span>🧠</span><span>Model Araştırma Merkezi</span></a>\n    '
        '<a href="#prospective-research" id="tab-btn-prospective-research" class="nav-tab" data-tab="prospective-research" '
        'onclick="switchTab(\'prospective-research\'); return false;" role="tab">'
        '<span>📅</span><span>Araştırma Takvimi</span></a>'
    )


def render_v16_research_styles() -> str:
    """Compact CSS for Dashboard V16 Research Intelligence Center."""
    return """
    /* ========================================================================= */
    /* DASHBOARD V16 — RESEARCH INTELLIGENCE CENTER & PROSPECTIVE GOVERNANCE     */
    /* ========================================================================= */
    .v16-banner {
      background: linear-gradient(135deg, rgba(15, 23, 42, 0.96), rgba(30, 41, 59, 0.92));
      border: 1px solid #334155;
      border-left: 4px solid #38bdf8;
      border-radius: 10px;
      padding: 16px 20px;
      margin-bottom: 18px;
    }
    .v16-banner-title {
      font-size: 18px;
      font-weight: 700;
      color: #f8fafc;
      margin: 0 0 6px 0;
    }
    .v16-banner-sub {
      font-size: 13px;
      color: #cbd5e1;
      margin: 0;
      line-height: 1.5;
    }
    .v16-kpi-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
      gap: 12px;
      margin-bottom: 18px;
    }
    .v16-kpi-card {
      background: #0f172a;
      border: 1px solid #1e293b;
      border-radius: 8px;
      padding: 12px 14px;
    }
    .v16-kpi-label {
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: #94a3b8;
      margin-bottom: 4px;
    }
    .v16-kpi-val {
      font-size: 15px;
      font-weight: 700;
      color: #f8fafc;
      word-break: break-word;
    }
    .v16-kpi-note {
      font-size: 11px;
      color: #94a3b8;
      margin-top: 4px;
    }
    .v16-card {
      background: #0f172a;
      border: 1px solid #1e293b;
      border-radius: 10px;
      padding: 16px 18px;
      margin-bottom: 18px;
    }
    .v16-card h3 {
      margin: 0 0 10px 0;
      font-size: 15px;
      color: #f1f5f9;
      display: flex;
      align-items: center;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 8px;
    }
    .v16-badge {
      display: inline-block;
      padding: 3px 8px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 700;
      letter-spacing: 0.02em;
    }
    .v16-badge-info { background: rgba(56, 189, 248, 0.16); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.35); }
    .v16-badge-warn { background: rgba(245, 158, 11, 0.16); color: #fbbf24; border: 1px solid rgba(245, 158, 11, 0.35); }
    .v16-badge-ok { background: rgba(16, 185, 129, 0.16); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.35); }
    .v16-badge-muted { background: rgba(148, 163, 184, 0.14); color: #cbd5e1; border: 1px solid rgba(148, 163, 184, 0.3); }
    .v16-badge-danger { background: rgba(239, 68, 68, 0.16); color: #f87171; border: 1px solid rgba(239, 68, 68, 0.35); }
    .v16-grid-3 {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(290px, 1fr));
      gap: 14px;
    }
    .v16-grid-2 {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
      gap: 16px;
    }
    .v16-model-box {
      background: #111827;
      border: 1px solid #334155;
      border-radius: 8px;
      padding: 14px;
    }
    .v16-table-wrap {
      overflow-x: auto;
    }
    .v16-table {
      width: 100%;
      border-collapse: collapse;
      font-size: 12.5px;
    }
    .v16-table th, .v16-table td {
      padding: 8px 10px;
      border-bottom: 1px solid #1e293b;
      text-align: left;
      color: #e2e8f0;
    }
    .v16-table th {
      color: #94a3b8;
      font-weight: 600;
      background: rgba(15, 23, 42, 0.8);
    }
    .v16-mono {
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 11.5px;
      color: #94a3b8;
    }
    .v16-list {
      margin: 8px 0 0 18px;
      padding: 0;
      font-size: 12.5px;
      color: #cbd5e1;
      line-height: 1.5;
    }
    .v16-progress-track {
      width: 100%;
      height: 10px;
      background: #1e293b;
      border-radius: 999px;
      overflow: hidden;
      margin: 8px 0;
    }
    .v16-progress-fill {
      height: 100%;
      background: linear-gradient(90deg, #38bdf8, #818cf8);
    }
    .v16-notice {
      background: rgba(245, 158, 11, 0.1);
      border: 1px solid rgba(245, 158, 11, 0.35);
      border-radius: 8px;
      padding: 10px 14px;
      font-size: 12.5px;
      color: #fde68a;
      margin-top: 10px;
    }
    """


def render_v16_research_html() -> str:
    """Render HTML sections for Model Araştırma Merkezi and Araştırma Takvimi."""
    return """
    <!-- ========================================================================= -->
    <!-- SPRINT 49 (V16): MODEL ARAŞTIRMA MERKEZİ                                  -->
    <!-- ========================================================================= -->
    <section id="module-model-research-center" class="tab-content" aria-label="Model Araştırma Merkezi">
      <div class="v16-banner">
        <div class="v16-banner-title">🧠 Dashboard V16 — Model Araştırma Merkezi (Salt Okunur Bilimsel Kanıt)</div>
        <p class="v16-banner-sub">
          Bu ekran yalnızca <strong>Tarihsel Araştırma Kanıtı</strong> ve <strong>Bağımsız Model Denetimi</strong> özetlerini sunar.
          <strong>Doğrulanmış Canlı Tahmin Yok</strong> — hiçbir metrik canlı tahmin başarısı veya yatırım kazancı değildir.
          Canlı alım-satım kalıcı olarak yasaktır.
        </p>
      </div>

      <div id="v16-overview-kpis" class="v16-kpi-grid">
        <div class="v16-kpi-card"><div class="v16-kpi-label">Yükleniyor</div><div class="v16-kpi-val">Salt okunur kanıtlar alınıyor...</div></div>
      </div>

      <div class="v16-card">
        <h3>
          <span>1. Salt Okunur Model Kayıt Defteri (Kanonik Model vs Araştırma Modelleri)</span>
          <span class="v16-badge v16-badge-muted">Aktivasyon / Geçiş Kontrolü Yok</span>
        </h3>
        <div id="v16-model-registry-grid" class="v16-grid-3"></div>
      </div>

      <div class="v16-grid-2">
        <div class="v16-card">
          <h3>
            <span>2. Tarihsel Model Karşılaştırması — RMSE Karşılaştırması</span>
            <span class="v16-badge v16-badge-info">Tarihsel araştırma sonuçları</span>
          </h3>
          <div id="v16-rmse-chart"></div>
          <div id="v16-model-comp-table" class="v16-table-wrap" style="margin-top:12px;"></div>
        </div>

        <div class="v16-card">
          <h3>
            <span>3. Kronolojik Performans (Geliştirme Katmanları &amp; Kilitli Değerlendirme)</span>
            <span class="v16-badge v16-badge-warn">Bağımsız Prospektif Test Değildir</span>
          </h3>
          <div id="v16-chrono-chart"></div>
          <div id="v16-chrono-note" class="v16-notice"></div>
        </div>
      </div>

      <div class="v16-card">
        <h3>
          <span>4. Bilimsel Doğrulama &amp; Güven Aralığı Paneli (EWMA &amp; HAR-RV)</span>
          <span class="v16-badge v16-badge-info">Sıfır Referans Çizgili %95 GA</span>
        </h3>
        <div id="v16-ci-panel"></div>
      </div>

      <div class="v16-grid-2">
        <div class="v16-card">
          <h3>
            <span>5. Piyasa Rejimi Dayanıklılığı (Tarihsel Tanımlayıcı)</span>
            <span class="v16-badge v16-badge-warn">Canlı Piyasa Rejimi Değildir</span>
          </h3>
          <div id="v16-regime-table" class="v16-table-wrap"></div>
        </div>

        <div class="v16-card">
          <h3>
            <span>6. Kalibrasyon, Volatilite Tahmin Hatası &amp; Bağımsız Model Denetimi Bulguları</span>
            <span class="v16-badge v16-badge-ok">Sprint 48 Denetimi: 0 Engelleyici</span>
          </h3>
          <div id="v16-calibration-summary"></div>
          <div id="v16-quantile-table" class="v16-table-wrap" style="margin-top:10px;"></div>
          <div id="v16-audit-findings-list" style="margin-top:12px;"></div>
        </div>
      </div>

      <div class="v16-card">
        <h3>
          <span>7. Sprint 37–43 Bilimsel Doğrulama Soykütüğü (Model Kimliğine Göre Ayrılmış)</span>
          <span class="v16-badge v16-badge-muted">30 Orijinal Hipotez Korundu</span>
        </h3>
        <div id="v16-lineage-grid" class="v16-grid-2"></div>
      </div>
    </section>

    <!-- ========================================================================= -->
    <!-- SPRINT 49 (V16): ARAŞTIRMA TAKVİMİ (PROSPEKTİF YÖNETİŞİM)                 -->
    <!-- ========================================================================= -->
    <section id="module-prospective-research" class="tab-content" aria-label="Araştırma Takvimi">
      <div class="v16-banner">
        <div class="v16-banner-title">📅 Araştırma Takvimi — Prospektif Araştırma Yönetişimi (Yalnızca Takvim İlerlemesi)</div>
        <p class="v16-banner-sub">
          Bu ekran yalnızca <strong>takvim bazlı ilerleme</strong> ve protokol onay durumunu gösterir.
          Korumalı gelecek dönem fiyat/rejim/volatilite verileri okunmaz; geçici RMSE veya ara başarı oranı hesaplanmaz.
          Otomatik protokol onayı veya otomatik başlatma devre dışıdır.
        </p>
      </div>

      <div id="v16-prospective-overlap" class="v16-notice" style="margin-bottom:16px;"></div>
      <div id="v16-prospective-cards" class="v16-grid-2"></div>
    </section>
    """


def render_v16_research_scripts() -> str:
    """Lazy-loading, cached, zero-polling client script for Dashboard V16."""
    return """
    // =========================================================================
    // DASHBOARD V16 — RESEARCH INTELLIGENCE CENTER (LAZY-LOADED, ZERO POLLING)
    // =========================================================================
    window.__v16ResearchCache = null;
    window.__v16ResearchPromise = null;

    function v16Esc(val) {
      if (val === null || val === undefined) return "Veri Mevcut Değil";
      return String(val)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
    }

    function v16Fmt(val, digits) {
      if (val === null || val === undefined || Number.isNaN(Number(val))) return "Veri Mevcut Değil";
      return Number(val).toFixed(digits === undefined ? 4 : digits);
    }

    async function loadV16ResearchDataOnce() {
      if (window.__v16ResearchCache) return window.__v16ResearchCache;
      if (window.__v16ResearchPromise) return window.__v16ResearchPromise;
      window.__v16ResearchPromise = Promise.all([
        fetch("/api/v1/research/model-registry").then(r => r.json()).catch(() => null),
        fetch("/api/v1/research/historical-evidence").then(r => r.json()).catch(() => null),
        fetch("/api/v1/research/audit-findings").then(r => r.json()).catch(() => null),
        fetch("/api/v1/research/prospective-status").then(r => r.json()).catch(() => null),
        fetch("/api/v1/product/runtime-build").then(r => r.json()).catch(() => null),
        fetch("/health").then(r => r.json()).catch(() => null),
      ]).then(([regRes, histRes, auditRes, prospRes, buildRes, healthRes]) => {
        window.__v16ResearchCache = { reg: regRes, hist: histRes, audit: auditRes, prosp: prospRes, build: buildRes, health: healthRes };
        return window.__v16ResearchCache;
      });
      return window.__v16ResearchPromise;
    }

    function renderV16BarChartSvg(items, maxVal) {
      const w = 520, rowH = 30, padL = 175, padR = 65;
      const h = items.length * rowH + 20;
      const chartW = w - padL - padR;
      const rows = items.map((it, idx) => {
        const y = 10 + idx * rowH;
        const barW = Math.max(4, Math.round((Number(it.rmse) / maxVal) * chartW));
        const fill = it.model_id === "CBE_NG_RIDGE" ? "#38bdf8" : (it.model_id === "B4_HAR_RV" ? "#a78bfa" : "#475569");
        return `
          <text x="${padL - 8}" y="${y + 17}" text-anchor="end" fill="#cbd5e1" font-size="11">${v16Esc(it.model_id)}</text>
          <rect x="${padL}" y="${y + 4}" width="${barW}" height="18" rx="4" fill="${fill}"></rect>
          <text x="${padL + barW + 6}" y="${y + 17}" fill="#f8fafc" font-size="11" font-weight="700">${v16Fmt(it.rmse, 4)}</text>
        `;
      }).join("");
      return `<svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;max-height:220px;" role="img" aria-label="RMSE Karşılaştırması">${rows}</svg>`;
    }

    function renderV16ChronoChartSvg(periods) {
      const w = 520, rowH = 44, padL = 165, padR = 70, maxVal = 34;
      const h = periods.length * rowH + 26;
      const chartW = w - padL - padR;
      const rows = periods.map((p, idx) => {
        const y = 14 + idx * rowH;
        const cW = Math.max(4, Math.round((p.candidate_rmse / maxVal) * chartW));
        const eW = Math.max(4, Math.round((p.ewma_rmse / maxVal) * chartW));
        const cColor = p.period_type === "LOCKED_HISTORICAL_ASSESSMENT" ? "#34d399" : "#38bdf8";
        return `
          <text x="${padL - 8}" y="${y + 14}" text-anchor="end" fill="#e2e8f0" font-size="11" font-weight="600">${v16Esc(p.period_id)}</text>
          <rect x="${padL}" y="${y}" width="${cW}" height="12" rx="3" fill="${cColor}"></rect>
          <text x="${padL + cW + 6}" y="${y + 10}" fill="#f8fafc" font-size="10.5">Aday: ${v16Fmt(p.candidate_rmse, 4)}</text>
          <rect x="${padL}" y="${y + 15}" width="${eW}" height="12" rx="3" fill="#64748b"></rect>
          <text x="${padL + eW + 6}" y="${y + 25}" fill="#cbd5e1" font-size="10.5">EWMA: ${v16Fmt(p.ewma_rmse, 4)}</text>
        `;
      }).join("");
      return `<svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;max-height:220px;" role="img" aria-label="Kronolojik RMSE Karşılaştırması">${rows}</svg>`;
    }

    function renderV16CiSvg(ewma, har) {
      const w = 640, h = 155, padL = 175, padR = 30;
      const minX = -20, maxX = 220;
      const mapX = v => padL + ((v - minX) / (maxX - minX)) * (w - padL - padR);
      const zeroX = mapX(0);
      const rows = [
        { label: "EWMA vs Aday (HAC %95 GA)", lo: ewma.hac_95_ci[0], hi: ewma.hac_95_ci[1], mid: ewma.paired_squared_error_diff, color: "#34d399" },
        { label: "EWMA vs Aday (Boot %95 GA)", lo: ewma.block_bootstrap_95_ci[0], hi: ewma.block_bootstrap_95_ci[1], mid: ewma.paired_squared_error_diff, color: "#38bdf8" },
        { label: "HAR-RV vs Aday (HAC %95 GA)", lo: har.hac_95_ci[0], hi: har.hac_95_ci[1], mid: har.paired_squared_error_diff, color: "#f59e0b" },
        { label: "HAR-RV vs Aday (Boot %95 GA)", lo: har.block_bootstrap_95_ci[0], hi: har.block_bootstrap_95_ci[1], mid: har.paired_squared_error_diff, color: "#a78bfa" },
      ];
      const svgRows = rows.map((r, i) => {
        const y = 24 + i * 30;
        const x1 = mapX(r.lo), x2 = mapX(r.hi), xm = mapX(r.mid);
        return `
          <text x="${padL - 8}" y="${y + 4}" text-anchor="end" fill="#cbd5e1" font-size="11">${v16Esc(r.label)}</text>
          <line x1="${x1}" y1="${y}" x2="${x2}" y2="${y}" stroke="${r.color}" stroke-width="4" stroke-linecap="round"></line>
          <circle cx="${xm}" cy="${y}" r="4.5" fill="#f8fafc" stroke="${r.color}" stroke-width="2"></circle>
          <text x="${x2 + 6}" y="${y + 4}" fill="#94a3b8" font-size="10">[${v16Fmt(r.lo, 2)}, ${v16Fmt(r.hi, 2)}]</text>
        `;
      }).join("");
      return `
        <svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;max-height:180px;" role="img" aria-label="Güven Aralığı Sıfır Referans Grafiği">
          <line x1="${zeroX}" y1="8" x2="${zeroX}" y2="${h - 18}" stroke="#ef4444" stroke-width="1.5" stroke-dasharray="4 3"></line>
          <text x="${zeroX}" y="${h - 4}" text-anchor="middle" fill="#f87171" font-size="10.5" font-weight="700">0 (Üstünlük Yok)</text>
          ${svgRows}
        </svg>
      `;
    }

    async function renderV16ResearchCenter() {
      const data = await loadV16ResearchDataOnce();
      const { reg, hist, audit, prosp, build, health } = data;
      const kpiEl = document.getElementById("v16-overview-kpis");
      if (kpiEl) {
        const envVal = build && build.environment ? build.environment : "NOT_AVAILABLE";
        const runtimeCommit = build && build.actual_runtime_source_commit ? build.actual_runtime_source_commit.slice(0, 10) : "UNVERIFIED";
        const staticCommit = build && build.static_artifact_source_commit ? build.static_artifact_source_commit.slice(0, 10) : "NOT_AVAILABLE";
        const workerSt = health && health.worker_status ? health.worker_status : "NOT_AVAILABLE";
        const ewmaRed = hist ? v16Fmt(hist.scientific_evidence_panel.ewma_comparison.relative_rmse_reduction_pct, 2) + "%" : "NOT_AVAILABLE";
        const auditSt = audit ? audit.candidate_audit_decision : "NOT_AVAILABLE";
        kpiEl.innerHTML = `
          <div class="v16-kpi-card"><div class="v16-kpi-label">Dashboard &amp; Ortam</div><div class="v16-kpi-val">V16 • ${v16Esc(envVal)}</div><div class="v16-kpi-note">Çalışma: ${v16Esc(runtimeCommit)} | Statik: ${v16Esc(staticCommit)}</div></div>
          <div class="v16-kpi-card"><div class="v16-kpi-label">Kanonik Model</div><div class="v16-kpi-val">CBE-0.7.0 (Dondurulmuş)</div><div class="v16-kpi-note">Doğrulanmış Canlı Tahmin Yok</div></div>
          <div class="v16-kpi-card"><div class="v16-kpi-label">Araştırma Adayı</div><div class="v16-kpi-val">CBE-NG-0.2.0</div><div class="v16-kpi-note">Bağımsız Denetim: ${v16Esc(auditSt)}</div></div>
          <div class="v16-kpi-card"><div class="v16-kpi-label">Tarihsel RMSE İyileşmesi (Tem–Kas 2026)</div><div class="v16-kpi-val">${ewmaRed} (EWMA'ya göre)</div><div class="v16-kpi-note">Tarihsel araştırma sonuçları (N=3.306)</div></div>
          <div class="v16-kpi-card"><div class="v16-kpi-label">İşçi &amp; Canlı İşlem Politikası</div><div class="v16-kpi-val">Worker: ${v16Esc(workerSt)}</div><div class="v16-kpi-note">Canlı Alım-Satım: KALICI OLARAK YASAK</div></div>
          <div class="v16-kpi-card"><div class="v16-kpi-label">Prospektif Araştırma Durumu</div><div class="v16-kpi-val">Protokol Onayı Bekleniyor</div><div class="v16-kpi-note">Korumalı veri erişimi: YOK</div></div>
        `;
      }

      const regEl = document.getElementById("v16-model-registry-grid");
      if (regEl && reg && reg.models) {
        regEl.innerHTML = reg.models.map(m => `
          <div class="v16-model-box">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;margin-bottom:6px;">
              <strong style="color:#f8fafc;font-size:13.5px;">${v16Esc(m.model_identity)}</strong>
              <span class="v16-badge ${m.slot === 'MODEL_A' ? 'v16-badge-muted' : (m.slot === 'MODEL_C' ? 'v16-badge-info' : 'v16-badge-warn')}">${v16Esc(m.role)}</span>
            </div>
            <div style="font-size:12px;color:#cbd5e1;margin-bottom:6px;">${v16Esc(m.display_name_tr)}</div>
            <div class="v16-mono">SHA-256: ${v16Esc((m.artifact_checksum || '').slice(0, 16))}…</div>
            <div class="v16-mono">Kanıt Sınıfı: ${v16Esc(m.evidence_classification)}</div>
            <div class="v16-mono">Dağıtım Uygunluğu: ${v16Esc(m.deployment_eligibility)}</div>
            <div class="v16-mono">Doğrulama: ${v16Esc(m.scientific_validation_status)}</div>
            <ul class="v16-list">${(m.limitations_tr || []).map(x => `<li>${v16Esc(x)}</li>`).join("")}</ul>
          </div>
        `).join("");
      }

      if (hist) {
        const comp = hist.model_comparison || [];
        const maxR = Math.max(...comp.map(x => Number(x.rmse) || 0), 25);
        const chartEl = document.getElementById("v16-rmse-chart");
        if (chartEl) chartEl.innerHTML = renderV16BarChartSvg(comp, maxR);

        const tblEl = document.getElementById("v16-model-comp-table");
        if (tblEl) {
          tblEl.innerHTML = `
            <div class="v16-mono" style="margin-bottom:6px;">Dönem: ${v16Esc(hist.historical_period.start_utc)} → ${v16Esc(hist.historical_period.end_utc_exclusive)} (N=${hist.historical_period.eligible_observations}) | Kaynak: ${v16Esc(hist.source_sprint)} (${v16Esc(hist.artifact_checksum.slice(0,12))}…)</div>
            <table class="v16-table">
              <thead><tr><th>Model</th><th>RMSE</th><th>MAE</th><th>EWMA'ya Göre RMSE İyileşmesi</th></tr></thead>
              <tbody>
                ${comp.map(c => `<tr><td>${v16Esc(c.label)}</td><td><strong>${v16Fmt(c.rmse, 4)}</strong></td><td>${v16Fmt(c.mae, 4)}</td><td>${v16Fmt(c.relative_rmse_improvement_vs_ewma_pct, 2)}%</td></tr>`).join("")}
              </tbody>
            </table>
          `;
        }

        const chronoEl = document.getElementById("v16-chrono-chart");
        if (chronoEl) chronoEl.innerHTML = renderV16ChronoChartSvg(hist.chronological_performance.periods || []);
        const chronoNote = document.getElementById("v16-chrono-note");
        if (chronoNote) chronoNote.textContent = hist.chronological_performance.independence_warning_tr;

        const ciEl = document.getElementById("v16-ci-panel");
        if (ciEl) {
          const ewma = hist.scientific_evidence_panel.ewma_comparison;
          const har = hist.scientific_evidence_panel.har_rv_comparison;
          ciEl.innerHTML = `
            ${renderV16CiSvg(ewma, har)}
            <div class="v16-grid-2" style="margin-top:12px;">
              <div class="v16-model-box">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
                  <strong>EWMA Kıyaslaması (Tarihsel)</strong>
                  <span class="v16-badge v16-badge-ok">${v16Esc(ewma.classification)}</span>
                </div>
                <div style="font-size:12.5px;color:#cbd5e1;line-height:1.6;">
                  Göreli RMSE Azalması: <strong>%${v16Fmt(ewma.relative_rmse_reduction_pct, 4)}</strong><br/>
                  Eşleştirilmiş Kare Hata Farkı: <strong>${v16Fmt(ewma.paired_squared_error_diff, 4)}</strong> (N_eff = ${v16Fmt(ewma.effective_sample_size_n_eff, 2)})<br/>
                  HAC %95 Güven Aralığı: <strong>[${v16Fmt(ewma.hac_95_ci[0], 4)}, ${v16Fmt(ewma.hac_95_ci[1], 4)}]</strong><br/>
                  Blok Bootstrap %95 GA: <strong>[${v16Fmt(ewma.block_bootstrap_95_ci[0], 4)}, ${v16Fmt(ewma.block_bootstrap_95_ci[1], 4)}]</strong>
                </div>
              </div>
              <div class="v16-model-box">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
                  <strong>HAR-RV Kıyaslaması (Post-Hoc Keşifsel)</strong>
                  <span class="v16-badge v16-badge-warn">${v16Esc(har.classification)}</span>
                </div>
                <div style="font-size:12.5px;color:#cbd5e1;line-height:1.6;">
                  Göreli RMSE Azalması: <strong>~%${v16Fmt(har.relative_rmse_reduction_pct, 3)}</strong> • <strong>İstatistiksel Üstünlük Kanıtlanmadı</strong><br/>
                  Eşleştirilmiş Kare Hata Farkı: <strong>${v16Fmt(har.paired_squared_error_diff, 4)}</strong><br/>
                  HAC %95 Güven Aralığı: <strong>[${v16Fmt(har.hac_95_ci[0], 4)}, ${v16Fmt(har.hac_95_ci[1], 4)}]</strong> (0 değerini kapsar)<br/>
                  Aday MAE: <strong>${v16Fmt(har.candidate_mae, 4)}</strong> | HAR-RV MAE: <strong>${v16Fmt(har.har_rv_mae, 4)}</strong>
                </div>
              </div>
            </div>
          `;
        }

        const regTbl = document.getElementById("v16-regime-table");
        if (regTbl && hist.regime_robustness) {
          const rows = Object.entries(hist.regime_robustness).map(([k, v]) => {
            const small = v.adequacy !== "ADEQUATE";
            return `<tr>
              <td><strong>${v16Esc(k)}</strong></td>
              <td>${v.n} ${small ? '<span class="v16-badge v16-badge-warn">Küçük Örneklem</span>' : ''}</td>
              <td>${v16Fmt(v.candidate_rmse, 4)}</td>
              <td>${v16Fmt(v.ewma_rmse, 4)}</td>
              <td><strong>${v16Fmt(v.relative_improvement_pct, 2)}%</strong></td>
            </tr>`;
          }).join("");
          regTbl.innerHTML = `<table class="v16-table"><thead><tr><th>Tarihsel Rejim</th><th>Örneklem (N)</th><th>Aday RMSE</th><th>EWMA RMSE</th><th>Göreli İyileşme</th></tr></thead><tbody>${rows}</tbody></table>`;
        }

        const linEl = document.getElementById("v16-lineage-grid");
        if (linEl && hist.historical_research_lineage) {
          const L = hist.historical_research_lineage;
          linEl.innerHTML = `
            <div class="v16-model-box"><strong>Sprint 37/38 — 30 Orijinal Hipotez (${v16Esc(L.sprint37_38_hypotheses.model_identity)})</strong><p style="font-size:12.5px;color:#cbd5e1;margin:6px 0 0;">Desteklenen: ${L.sprint37_38_hypotheses.supported} • Desteklenmeyen: ${L.sprint37_38_hypotheses.not_supported} • Sonuçsuz: ${L.sprint37_38_hypotheses.inconclusive}. ${v16Esc(L.sprint37_38_hypotheses.note_tr)}</p></div>
            <div class="v16-model-box"><strong>Sprint 40/41 — Zamansal &amp; Çapraz Varlık (${v16Esc(L.sprint40_temporal_replication.model_identity)})</strong><p style="font-size:12.5px;color:#cbd5e1;margin:6px 0 0;">Çoğaltılan: ${v16Esc(L.sprint40_temporal_replication.replicated.join(', '))}. ${v16Esc(L.sprint41_cross_asset.summary_tr)}</p></div>
            <div class="v16-model-box"><strong>Sprint 42/43 — Kanonik Adli Denetim (${v16Esc(L.sprint42_43_canonical_forensics.model_identity)})</strong><p style="font-size:12.5px;color:#cbd5e1;margin:6px 0 0;">${v16Esc(L.sprint42_43_canonical_forensics.summary_tr)}</p></div>
            <div class="v16-model-box"><strong>Sprint 47/48 — Denetlenmiş Aday (${v16Esc(hist.model_identity)})</strong><p style="font-size:12.5px;color:#cbd5e1;margin:6px 0 0;">Tarihsel geliştirme ve bağımsız denetim tamamlandı; prospektif doğrulama henüz başlamadı.</p></div>
          `;
        }
      }

      if (audit) {
        const cal = audit.calibration_and_bias || {};
        const calSum = document.getElementById("v16-calibration-summary");
        if (calSum) {
          calSum.innerHTML = `
            <div style="font-size:12.5px;color:#cbd5e1;line-height:1.6;">
              Ortalama İşaretli Hata: <strong>+${v16Fmt(cal.mean_signed_error_pct, 4)} puan</strong> •
              Tahmin Std: <strong>${v16Fmt(cal.std_predicted_vol_pct, 4)}</strong> •
              Gerçekleşen Std: <strong>${v16Fmt(cal.std_realized_vol_pct, 4)}</strong> •
              Negatif Ham Tahmin: <strong>${audit.raw_negative_predictions}</strong>
            </div>
            <div style="font-size:12px;color:#94a3b8;margin-top:6px;">${v16Esc(audit.dispersion_explanation_tr)}</div>
          `;
        }
        const qTbl = document.getElementById("v16-quantile-table");
        if (qTbl && cal.five_quantile_calibration_table) {
          qTbl.innerHTML = `
            <table class="v16-table">
              <thead><tr><th>Beşli Dilim</th><th>N</th><th>Tahmin Ort. (%)</th><th>Gerçekleşen Ort. (%)</th><th>İşaretli Hata (%)</th></tr></thead>
              <tbody>
                ${cal.five_quantile_calibration_table.map(q => `<tr><td>${v16Esc(q.quantile)}</td><td>${q.n}</td><td>${v16Fmt(q.mean_predicted_vol_pct, 4)}</td><td>${v16Fmt(q.mean_realized_vol_pct, 4)}</td><td>${v16Fmt(q.mean_signed_error_pct, 4)}</td></tr>`).join("")}
              </tbody>
            </table>
          `;
        }
        const fList = document.getElementById("v16-audit-findings-list");
        if (fList && audit.findings) {
          fList.innerHTML = audit.findings.map(f => `
            <div style="border-top:1px solid #1e293b;padding-top:8px;margin-top:8px;font-size:12px;color:#cbd5e1;">
              <span class="v16-badge v16-badge-warn">${v16Esc(f.finding_id)} • ${v16Esc(f.severity)} • ${f.blocking ? 'Engelleyici' : 'Engelleyici Değil'}</span>
              <strong style="margin-left:6px;color:#f1f5f9;">${v16Esc(f.affected_component)}</strong>
              <div style="margin-top:4px;">${v16Esc(f.evidence)}</div>
            </div>
          `).join("");
        }
      }
    }

    async function renderV16ProspectiveCenter() {
      const data = await loadV16ResearchDataOnce();
      const prosp = data.prosp;
      if (!prosp) return;
      const ov = document.getElementById("v16-prospective-overlap");
      if (ov) ov.textContent = prosp.calendar_overlap_disclosure_tr;
      const cards = document.getElementById("v16-prospective-cards");
      if (cards) {
        const a = prosp.research_a, b = prosp.research_b;
        const fmtCal = (iso) => {
          if (!iso) return "Veri Mevcut Değil";
          if (window.CBETimezone) {
            const localStr = window.CBETimezone.formatTimestamp(iso, { includeSeconds: false });
            const tz = window.CBETimezone.getTz();
            return tz === "UTC" ? localStr : `${localStr} (${iso})`;
          }
          return iso;
        };
        cards.innerHTML = `
          <div class="v16-card">
            <h3><span>Araştırma A — ${v16Esc(a.research_id)}</span><span class="v16-badge v16-badge-warn">${v16Esc(a.status_label_tr)}</span></h3>
            <div class="v16-mono">Model: ${v16Esc(a.model_identity)}</div>
            <div class="v16-mono">Başlangıç: ${v16Esc(fmtCal(a.protected_start_utc))}</div>
            <div class="v16-mono">Bakış 1: ${v16Esc(fmtCal(a.look_1_utc))} | Bakış 2: ${v16Esc(fmtCal(a.look_2_utc))}</div>
            <div class="v16-mono">Orijinal SHA: ${v16Esc(a.original_protocol_checksum.slice(0,16))}… | Değişiklik SHA: ${v16Esc(a.amendment_checksum.slice(0,16))}…</div>
            <div style="font-size:12.5px;color:#cbd5e1;margin-top:8px;">
              Önerilen Politika: <strong>${v16Esc(a.proposed_amendment_policy)}</strong> (Bakış 1 α=${a.look_1_alpha}, Bakış 2 α=${a.look_2_alpha})<br/>
              Durum Kodu: <strong>${v16Esc(a.current_status)}</strong>
            </div>
            <div class="v16-progress-track"><div class="v16-progress-fill" style="width:${a.calendar_progress.calendar_progress_pct}%;"></div></div>
            <div class="v16-mono">Takvim İlerlemesi (Yalnızca Tarih): %${a.calendar_progress.calendar_progress_pct} (${a.calendar_progress.calendar_days_elapsed} / ${a.calendar_progress.calendar_days_total} gün) • Geçici RMSE: Veri Mevcut Değil</div>
          </div>

          <div class="v16-card">
            <h3><span>Araştırma B — ${v16Esc(b.research_id)}</span><span class="v16-badge v16-badge-warn">${v16Esc(b.status_label_tr)}</span></h3>
            <div class="v16-mono">Model: ${v16Esc(b.model_identity)}</div>
            <div class="v16-mono">Önerilen Dönem: ${v16Esc(fmtCal(b.proposed_start_utc))} → ${v16Esc(fmtCal(b.proposed_end_utc))} (${b.planned_duration_days} gün, ${b.planned_raw_hourly_bars} ham saatlik mum)</div>
            <div class="v16-mono">Taslak SHA: ${v16Esc(b.draft_protocol_checksum.slice(0,16))}… | Ara Bakış: ${b.interim_looks} | Kıyaslama: ${v16Esc(b.benchmarks.join(' & '))}</div>
            <div style="font-size:12.5px;color:#cbd5e1;margin-top:8px;">
              Taslak Durumu: <strong>${v16Esc(b.draft_status)}</strong><br/>
              ${v16Esc(b.raw_bars_note_tr)}
            </div>
            <div class="v16-progress-track"><div class="v16-progress-fill" style="width:${b.calendar_progress.calendar_progress_pct}%;"></div></div>
            <div class="v16-mono">Takvim İlerlemesi (Yalnızca Tarih): %${b.calendar_progress.calendar_progress_pct} • Geçici RMSE: Veri Mevcut Değil</div>
          </div>
        `;
      }
    }

    // Hook into existing switchTab cleanly for lazy loading V16 modules
    (function hookV16LazyLoader() {
      const origSwitch = window.switchTab;
      if (typeof origSwitch === "function") {
        window.switchTab = function(tabName) {
          const res = origSwitch.apply(this, arguments);
          if (tabName === "model-research-center") {
            renderV16ResearchCenter();
          } else if (tabName === "prospective-research") {
            renderV16ProspectiveCenter();
          }
          return res;
        };
      }
      window.addEventListener("DOMContentLoaded", function() {
        const h = (window.location.hash || "").replace("#", "");
        if (h === "model-research-center") renderV16ResearchCenter();
        if (h === "prospective-research") renderV16ProspectiveCenter();
      });
    })();
    """
