"""Dashboard V17 — Ekonomik Yönetim (Inactive Simulation-Only Economic Intelligence UI).

10 functional Turkish views powered by read-only /api/economic/v1/* endpoints:
1. Ekonomik Genel Bakış
2. Sanal Portföyler (+ detail drawer/panel for all 6 portfolios)
3. Sanal İşlemler
4. Varlık Dağılımı
5. Risk Analizi
6. Performans Karşılaştırması (Geçmiş Araştırma vs İleriye Dönük Gözlem — strictly separated)
7. İşlem Maliyetleri
8. Gözlem Protokolü (DRAFT_V2, no functional lock/start buttons)
9. Ekonomik Araştırma Kanıtları (18 registry entries with filters)
10. Veri Altyapısı ve Sistem Güvenliği (Data readiness + 14-item Activation Matrix)
"""

from __future__ import annotations


def render_v17_economic_nav_tab() -> str:
    return (
        '<a href="#economic-platform" id="tab-btn-economic-platform" class="nav-tab nav-tab-v17" '
        'data-tab="economic-platform" data-module="economic-platform" '
        'onclick="switchTab(\'economic-platform\'); return false;" '
        'role="tab" aria-controls="module-economic-platform">'
        '<span>💼</span><span>Ekonomik Yönetim</span> '
        '<span class="badge badge-warn" style="margin-left:4px;font-size:9px;">V17</span></a>'
    )


def render_v17_economic_styles() -> str:
    return """
    /* Dashboard V17 — Ekonomik Yönetim Workspace */
    .econ-banner {
      background: rgba(245, 158, 11, 0.12);
      border: 1px solid rgba(245, 158, 11, 0.4);
      border-radius: 8px;
      padding: 12px 16px;
      margin-bottom: 16px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 10px;
    }
    .econ-subnav {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin-bottom: 16px;
      border-bottom: 1px solid var(--border);
      padding-bottom: 10px;
    }
    .econ-subbtn {
      background: #0f172a;
      color: var(--text-muted);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 7px 12px;
      font-size: 12.5px;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.15s ease;
    }
    .econ-subbtn:hover { color: #fff; border-color: var(--accent); }
    .econ-subbtn.active {
      background: rgba(59, 130, 246, 0.18);
      color: #93c5fd;
      border-color: var(--accent);
    }
    .econ-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
      gap: 12px;
      margin-bottom: 16px;
    }
    .econ-kpi {
      background: var(--card-bg);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 14px;
    }
    .econ-kpi-label { font-size: 11.5px; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.4px; }
    .econ-kpi-val { font-size: 20px; font-weight: 800; margin-top: 4px; font-family: var(--font-mono); color: #fff; }
    .econ-kpi-sub { font-size: 11px; color: var(--text-dim); margin-top: 4px; }
    .econ-card {
      background: var(--card-bg);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 16px;
      margin-bottom: 16px;
    }
    .econ-card h3 { font-size: 15px; margin-bottom: 10px; color: #f8fafc; }
    .econ-table-wrap { width: 100%; overflow-x: auto; }
    .econ-table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
    .econ-table th, .econ-table td {
      text-align: left;
      padding: 8px 10px;
      border-bottom: 1px solid var(--border);
      white-space: nowrap;
    }
    .econ-table th { color: var(--text-muted); font-weight: 700; font-size: 11px; text-transform: uppercase; }
    .econ-empty {
      background: #0d1322;
      border: 1px dashed #334155;
      border-radius: 8px;
      padding: 20px;
      text-align: center;
      color: var(--text-muted);
      font-size: 13px;
    }
    .econ-bar-track {
      background: #0f172a;
      border-radius: 4px;
      height: 10px;
      width: 100%;
      overflow: hidden;
      display: flex;
      margin-top: 6px;
    }
    .econ-filter-row { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }
    .econ-select, .econ-input {
      background: #0f172a;
      color: #f3f4f6;
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 6px 10px;
      font-size: 12.5px;
    }
    """


def render_v17_economic_html() -> str:
    return """
    <section id="module-economic-platform" class="tab-content" aria-label="Ekonomik Yönetim Platformu V17">
      <div class="econ-banner">
        <div>
          <strong style="color:#fbbf24;">⚠️ SADECE SİMÜLASYON &amp; PASİF TASARIM MODU (V17)</strong>
          <div style="font-size:12px;color:#cbd5e1;margin-top:2px;">
            Gerçek işlem kalıcı olarak yasaktır. İleriye dönük sanal portföy gözlemi <strong>DRAFT / Başlatılmadı</strong> durumundadır. Gerçek bakiye başlatılmamıştır.
          </div>
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          <span class="badge badge-danger">GERÇEK İŞLEM YASAK</span>
          <span class="badge badge-warn">GÖZLEM: BAŞLATILMADI</span>
          <span class="badge badge-frozen">PROTOKOL: DRAFT_V2 (KİLİTSİZ)</span>
        </div>
      </div>

      <div class="econ-subnav" role="tablist" aria-label="Ekonomik Yönetim Alt Bölümleri">
        <button class="econ-subbtn active" data-econ-view="overview" type="button">1. Ekonomik Genel Bakış</button>
        <button class="econ-subbtn" data-econ-view="portfolios" type="button">2. Sanal Portföyler</button>
        <button class="econ-subbtn" data-econ-view="transactions" type="button">3. Sanal İşlemler</button>
        <button class="econ-subbtn" data-econ-view="allocation" type="button">4. Varlık Dağılımı</button>
        <button class="econ-subbtn" data-econ-view="risk" type="button">5. Risk Analizi</button>
        <button class="econ-subbtn" data-econ-view="performance" type="button">6. Performans Karşılaştırması</button>
        <button class="econ-subbtn" data-econ-view="costs" type="button">7. İşlem Maliyetleri</button>
        <button class="econ-subbtn" data-econ-view="protocol" type="button">8. Gözlem Protokolü</button>
        <button class="econ-subbtn" data-econ-view="evidence" type="button">9. Ekonomik Araştırma Kanıtları</button>
        <button class="econ-subbtn" data-econ-view="readiness" type="button">10. Veri Altyapısı ve Sistem Güvenliği</button>
      </div>

      <div id="econ-v17-content">
        <div class="econ-empty">Ekonomik Yönetim Platformu V17 yükleniyor...</div>
      </div>
    </section>
    """


def render_v17_economic_scripts() -> str:
    return r"""
    (function() {
      const econState = {
        loaded: false,
        activeView: 'overview',
        selectedPortfolioId: null,
        data: {},
      };

      function escHtml(v) {
        return String(v === null || v === undefined ? '' : v)
          .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
      }

      function fmtNull(v, suffix) {
        if (v === null || v === undefined) return '<span style="color:#64748b;">null (Başlatılmadı)</span>';
        return escHtml(v) + (suffix || '');
      }

      async function loadEconomicData() {
        if (econState.loaded) return;
        const eps = [
          ['status', '/api/economic/v1/status'],
          ['portfolios', '/api/economic/v1/portfolios'],
          ['transactions', '/api/economic/v1/transactions'],
          ['performance', '/api/economic/v1/performance'],
          ['risk', '/api/economic/v1/risk'],
          ['costs', '/api/economic/v1/costs'],
          ['evidence', '/api/economic/v1/evidence'],
          ['protocol', '/api/economic/v1/protocol'],
          ['dataReadiness', '/api/economic/v1/data-readiness'],
          ['activation', '/api/economic/v1/activation-readiness'],
        ];
        const results = await Promise.all(eps.map(async ([k, url]) => {
          const r = await fetch(url);
          return [k, await r.json()];
        }));
        results.forEach(([k, val]) => { econState.data[k] = val; });
        econState.loaded = true;
      }

      function renderView(view) {
        econState.activeView = view;
        document.querySelectorAll('.econ-subbtn').forEach(b => {
          b.classList.toggle('active', b.getAttribute('data-econ-view') === view);
        });
        const root = document.getElementById('econ-v17-content');
        if (!root) return;
        const d = econState.data;
        if (!d.status) { root.innerHTML = '<div class="econ-empty">Veri yükleniyor...</div>'; return; }

        if (view === 'overview') {
          const st = d.status;
          const ports = d.portfolios.portfolios || [];
          const act = d.activation;
          const metCnt = (act.gates || []).filter(g => g.met).length;
          const stateColor = st.observation_active ? '#34d399' : (st.campaign_state === 'INTEGRITY_REVIEW_REQUIRED' || st.campaign_state === 'DATA_UNAVAILABLE' ? '#f87171' : '#fbbf24');
          const startStr = st.actual_observation_start_utc || 'Başlatılmadı';
          const endStr = st.actual_observation_end_utc || 'Planlanmadı';
          const elapsedStr = st.actual_elapsed_duration_hours !== null && st.actual_elapsed_duration_hours !== undefined ? `${st.actual_elapsed_duration_hours} saat` : '—';
          const remStr = st.remaining_duration_hours !== null && st.remaining_duration_hours !== undefined ? `${st.remaining_duration_hours} saat` : '—';
          const nextRevStr = st.next_scheduled_review_utc || '—';
          const hbStr = st.last_scheduler_heartbeat_utc || '—';
          root.innerHTML = `
            <div class="econ-banner">
              <div><strong style="color:${stateColor};">${escHtml(st.campaign_state_tr)}</strong> · <span>${escHtml(st.scheduler_status_tr || '')}</span></div>
              <div style="display:flex;flex-wrap:wrap;gap:6px;font-size:11px;">
                <span class="badge">Gerçek para kullanılmıyor</span>
                <span class="badge">Gerçek ticaret devre dışı</span>
                <span class="badge">Yedekleme şu aşamada devre dışı</span>
                <span class="badge">Korunan bilimsel sonuçlar kısıtlı</span>
              </div>
            </div>
            <div class="econ-grid">
              <div class="econ-kpi"><div class="econ-kpi-label">Planlanan Sanal Sermaye</div><div class="econ-kpi-val">60.000 USDT</div><div class="econ-kpi-sub">6 bağımsız sanal portföy × 10.000 USDT</div></div>
              <div class="econ-kpi"><div class="econ-kpi-label">Gözlem Durumu</div><div class="econ-kpi-val" style="color:${stateColor};font-size:15px;">${escHtml(st.campaign_state_tr)}</div><div class="econ-kpi-sub">Başlangıç: ${escHtml(startStr)} | Bitiş: ${escHtml(endStr)}</div></div>
              <div class="econ-kpi"><div class="econ-kpi-label">Geçen / Kalan Süre</div><div class="econ-kpi-val" style="font-size:16px;">${escHtml(elapsedStr)} / ${escHtml(remStr)}</div><div class="econ-kpi-sub">Sonraki Değerleme: ${escHtml(nextRevStr)}</div></div>
              <div class="econ-kpi"><div class="econ-kpi-label">Zamanlayıcı Kalp Atışı</div><div class="econ-kpi-val" style="font-size:14px;">${escHtml(st.scheduler_status_tr || '—')}</div><div class="econ-kpi-sub">Son Kalp Atışı: ${escHtml(hbStr)}</div></div>
              <div class="econ-kpi"><div class="econ-kpi-label">Korunan Performans (Seçenek B)</div><div class="econ-kpi-val" style="color:#94a3b8;font-size:15px;">Kısıtlı</div><div class="econ-kpi-sub">Özsermaye / Getiri / K-Z: null (kısıtlı) · Kapılar: ${metCnt}/${(act.gates || []).length}</div></div>
            </div>
            <div class="econ-card">
              <h3>6 Planlanan Sanal Portföy Özeti (Pasif / Başlatılmadı)</h3>
              <div class="econ-table-wrap">
                <table class="econ-table">
                  <thead><tr><th>Portföy</th><th>Politika Referansı</th><th>Planlanan Sermaye</th><th>Güncel Değer</th><th>Net Getiri</th><th>Dengeleme</th><th>Durum</th></tr></thead>
                  <tbody>
                    ${ports.map(p => `<tr>
                      <td><a href="#economic-platform" class="econ-port-link" data-pid="${escHtml(p.portfolio_id)}" style="color:#60a5fa;text-decoration:none;font-weight:600;">${escHtml(p.display_name_tr)}</a></td>
                      <td><code>${escHtml(p.policy_ref)}</code></td>
                      <td>10.000 USDT</td>
                      <td>${fmtNull(p.current_equity_usdt)}</td>
                      <td>${fmtNull(p.net_return_pct)}</td>
                      <td>${escHtml(p.rebalance_schedule)}</td>
                      <td><span class="badge badge-warn">${escHtml(p.observation_state_tr)}</span></td>
                    </tr>`).join('')}
                  </tbody>
                </table>
              </div>
            </div>
            <div class="econ-card">
              <h3>İleriye Dönük Performans Grafiği</h3>
              <div class="econ-empty">İleriye dönük sanal portföy gözlemi henüz başlatılmadığı için canlı özsermaye eğrisi bulunmamaktadır. Tarihsel araştırma sonuçları için <strong>6. Performans Karşılaştırması</strong> sekmesini kullanın.</div>
            </div>`;
          root.querySelectorAll('.econ-port-link').forEach(a => a.addEventListener('click', (e) => {
            e.preventDefault();
            econState.selectedPortfolioId = a.getAttribute('data-pid');
            renderView('portfolios');
          }));
        }

        else if (view === 'portfolios') {
          const ports = d.portfolios.portfolios || [];
          const sel = ports.find(p => p.portfolio_id === econState.selectedPortfolioId) || ports[0];
          root.innerHTML = `
            <div class="econ-filter-row">
              ${ports.map(p => `<button class="econ-subbtn ${sel && p.portfolio_id === sel.portfolio_id ? 'active' : ''}" data-pick-port="${escHtml(p.portfolio_id)}" type="button">${escHtml(p.portfolio_id.replace('PORTFOLIO_', ''))}</button>`).join('')}
            </div>
            ${sel ? `
            <div class="econ-card">
              <h3>${escHtml(sel.display_name_tr)} <span class="badge badge-warn">${escHtml(sel.observation_state_tr)}</span></h3>
              <p style="color:#cbd5e1;font-size:13px;margin-bottom:12px;">${escHtml(sel.description_tr)}</p>
              <div class="econ-table-wrap">
                <table class="econ-table">
                  <tbody>
                    <tr><th>Portföy Kimliği</th><td><code>${escHtml(sel.portfolio_id)}</code></td><th>Politika Referansı</th><td><code>${escHtml(sel.policy_ref)}</code></td></tr>
                    <tr><th>Planlanan Sermaye</th><td>10.000 USDT (Başlatılmadı)</td><th>Güncel Özsermaye</th><td>${fmtNull(sel.current_equity_usdt)}</td></tr>
                    <tr><th>Gerçekleşen K/Z</th><td>${fmtNull(sel.realized_pnl_usdt)}</td><th>Gerçekleşmemiş K/Z</th><td>${fmtNull(sel.unrealized_pnl_usdt)}</td></tr>
                    <tr><th>Net Getiri</th><td>${fmtNull(sel.net_return_pct)}</td><th>Maksimum Düşüş</th><td>${fmtNull(sel.drawdown_pct)}</td></tr>
                    <tr><th>İşlem Maliyetleri</th><td>${fmtNull(sel.transaction_costs_usdt)}</td><th>Dengeleme Takvimi</th><td>${escHtml(sel.rebalance_schedule)}</td></tr>
                    <tr><th>Gerçekleşen Dağılım</th><td>${escHtml(sel.actual_allocation_label_tr)}</td><th>Veri Hazırlığı</th><td><code>${escHtml(sel.data_availability)}</code></td></tr>
                    <tr><th>Protokol Referansı</th><td><code>${escHtml(sel.protocol_reference)}</code></td><th>Politika SHA-256</th><td><code style="font-size:11px;">${escHtml(sel.policy_implementation_sha256)}</code></td></tr>
                  </tbody>
                </table>
              </div>
              ${sel.target_weights_note_tr ? `<div style="margin-top:10px;font-size:12px;color:#fbbf24;">ℹ️ ${escHtml(sel.target_weights_note_tr)}</div>` : ''}
            </div>` : ''}`;
          root.querySelectorAll('[data-pick-port]').forEach(btn => btn.addEventListener('click', () => {
            econState.selectedPortfolioId = btn.getAttribute('data-pick-port');
            renderView('portfolios');
          }));
        }

        else if (view === 'transactions') {
          const tx = d.transactions;
          root.innerHTML = `
            <div class="econ-card">
              <h3>Sanal İşlemler Defteri (Salt Okunur — Gerçek Emir Girişi Yok)</h3>
              <div class="econ-filter-row">
                <select class="econ-select" aria-label="Portföy Filtresi"><option>Tüm Portföyler</option>${(d.portfolios.portfolios||[]).map(p=>`<option>${escHtml(p.portfolio_id)}</option>`).join('')}</select>
                <select class="econ-select" aria-label="Varlık Filtresi"><option>Tüm Varlıklar</option><option>BTCUSDT</option><option>ETHUSDT</option><option>SOLUSDT</option><option>BNBUSDT</option></select>
                <select class="econ-select" aria-label="Yön Filtresi"><option>Alış &amp; Satış</option><option>BUY</option><option>SELL</option></select>
              </div>
              <div class="econ-empty">${escHtml(tx.empty_state_tr)} (Gözlem aktif değil; sentetik test işlemleri normal görünümden izoledir.)</div>
            </div>`;
        }

        else if (view === 'allocation') {
          const ports = d.portfolios.portfolios || [];
          const colors = { USDT_RESERVE: '#64748b', BTCUSDT: '#f59e0b', ETHUSDT: '#3b82f6', SOLUSDT: '#8b5cf6', BNBUSDT: '#10b981', DYNAMIC_RISKY_POOL: '#06b6d4' };
          root.innerHTML = `
            <div class="econ-card">
              <h3>Hedef Dağılım vs Gerçekleşen Dağılım</h3>
              <div style="font-size:12px;color:#94a3b8;margin-bottom:12px;">Gerçekleşen Dağılım: <strong>Henüz oluşturulmadı</strong> (Gözlem başlatılmadı). Aşağıda yalnızca onaylı statik hedef kuralları gösterilmektedir.</div>
              ${ports.map(p => {
                const segs = Object.entries(p.target_weights).filter(([,v]) => v !== null && v > 0);
                return `<div style="margin-bottom:14px;padding-bottom:10px;border-bottom:1px solid var(--border);">
                  <div style="display:flex;justify-content:space-between;font-size:13px;">
                    <strong>${escHtml(p.display_name_tr)}</strong>
                    <span style="color:#94a3b8;font-size:11.5px;">${segs.map(([k,v]) => `${k}: ${(v*100).toFixed(0)}%`).join(' | ')}</span>
                  </div>
                  <div class="econ-bar-track">
                    ${segs.map(([k,v]) => `<div style="width:${(v*100).toFixed(1)}%;background:${colors[k]||'#3b82f6'};" title="${k}: ${(v*100).toFixed(0)}%"></div>`).join('')}
                  </div>
                  <div style="font-size:11px;color:#64748b;margin-top:4px;">Gerçekleşen Dağılım: Henüz oluşturulmadı</div>
                </div>`;
              }).join('')}
            </div>`;
        }

        else if (view === 'risk') {
          const rk = d.risk;
          root.innerHTML = `
            <div class="econ-card">
              <h3>İleriye Dönük Risk Metrikleri (Başlatılmadı)</h3>
              <div class="econ-empty">Gözlem başlatılmadığı için Sharpe, Sortino, Calmar, Maksimum Düşüş ve Gerçekleşen Volatilite değerleri <strong>null</strong> olarak korunmaktadır (sıfır olarak uydurulmaz). Gerekçe: <code>${escHtml(rk.undefined_reason)}</code></div>
            </div>
            <div class="econ-card">
              <h3>Statik Politika Konsantrasyon ve Rezerv Sınırları</h3>
              <div class="econ-table-wrap"><table class="econ-table">
                <thead><tr><th>Portföy</th><th>Hedef USDT Rezervi</th><th>Tekil Riskli Varlık Tavanı</th></tr></thead>
                <tbody>${(rk.static_policy_constraints||[]).map(c => `<tr><td><code>${escHtml(c.portfolio_id)}</code></td><td>${(c.target_reserve*100).toFixed(0)}%</td><td>${(c.max_single_risky_cap*100).toFixed(0)}%</td></tr>`).join('')}</tbody>
              </table></div>
            </div>`;
        }

        else if (view === 'performance') {
          const perf = d.performance;
          const hist = perf.historical_research;
          const prosp = perf.prospective_paper_observation;
          root.innerHTML = `
            <div class="econ-card">
              <h3>A. Geçmiş Araştırma Sonuçları <span class="badge badge-frozen">${escHtml(hist.classification)}</span></h3>
              <div style="font-size:12px;color:#fbbf24;margin-bottom:10px;">⚠️ ${escHtml(hist.series_note_tr)} Dönem: ${escHtml(hist.period_utc)} | Başlangıç: 10.000 USDT | Maliyet: ${escHtml(hist.cost_assumption)} | Karar: <code>${escHtml(hist.verdict)}</code></div>
              <div class="econ-table-wrap"><table class="econ-table">
                <thead><tr><th>Portföy</th><th>Takvim</th><th>Net Getiri</th><th>Maks. Düşüş</th><th>Sharpe</th><th>Toplam Maliyet</th><th>İstatistiksel Kabul</th></tr></thead>
                <tbody>${(hist.rows||[]).map(r => `<tr><td><code>${escHtml(r.portfolio)}</code></td><td>${escHtml(r.schedule)}</td><td>+${r.net_return_pct.toFixed(2)}%</td><td>${r.max_drawdown_pct.toFixed(2)}%</td><td>${r.sharpe.toFixed(3)}</td><td>${r.costs_usdt.toFixed(2)} USDT</td><td><span class="badge badge-warn">HAYIR (p ≥ 0.05)</span></td></tr>`).join('')}</tbody>
              </table></div>
            </div>
            <div class="econ-card">
              <h3>B. İleriye Dönük Sanal Portföy Gözlemi <span class="badge badge-warn">BAŞLATILMADI</span></h3>
              <div class="econ-empty">${escHtml(prosp.empty_state_tr)}</div>
            </div>`;
        }

        else if (view === 'costs') {
          const cs = d.costs;
          root.innerHTML = `
            <div class="econ-card">
              <h3>Modellenmiş İşlem Maliyeti Varsayımları</h3>
              <p style="font-size:12px;color:#fbbf24;margin-bottom:10px;">ℹ️ ${escHtml(cs.disclaimer_tr)} Önerilen birincil senaryo: <code>${escHtml(cs.primary_proposed_scenario)}</code></p>
              <div class="econ-table-wrap"><table class="econ-table">
                <thead><tr><th>Senaryo</th><th>Komisyon (bps / yön)</th><th>Kayma / Slippage (bps / yön)</th><th>Min. İşlem Tutarı</th></tr></thead>
                <tbody>${Object.entries(cs.scenarios||{}).map(([k,v]) => `<tr><td><code>${escHtml(k)}</code></td><td>${escHtml(v.commission_bps)} bps</td><td>${escHtml(v.slippage_bps)} bps</td><td>${escHtml(v.min_notional_usdt)} USDT</td></tr>`).join('')}</tbody>
              </table></div>
              <div style="margin-top:12px;font-size:12.5px;color:#94a3b8;">Gerçekleşen Kümülatif Maliyetler: <strong>null</strong> (<code>${escHtml(cs.actual_cumulative_costs.reason)}</code>)</div>
            </div>`;
        }

        else if (view === 'protocol') {
          const pr = d.protocol;
          root.innerHTML = `
            <div class="econ-card">
              <h3>Prospektif Gözlem Protokolü — ${escHtml(pr.protocol_identity)} <span class="badge badge-warn">${escHtml(pr.status)}</span></h3>
              <div class="econ-table-wrap"><table class="econ-table">
                <tbody>
                  <tr><th>Protokol Kimliği</th><td><code>${escHtml(pr.protocol_identity)}</code></td><th>Kilit Durumu</th><td><span class="badge badge-danger">KİLİTLİ DEĞİL</span></td></tr>
                  <tr><th>DRAFT_V2 SHA-256</th><td><code style="font-size:11px;">${escHtml(pr.protocol_sha256 || 'Yükleniyor')}</code></td><th>Korunan DRAFT_V1 SHA-256</th><td><code style="font-size:11px;">${escHtml(pr.draft_v1_preserved_sha256)}</code></td></tr>
                  <tr><th>Önerilen Süre</th><td>${escHtml(pr.proposed_duration_days)} gün (asgari)</td><th>Gerçek Başlangıç</th><td>${fmtNull(pr.actual_observation_start_utc)}</td></tr>
                </tbody>
              </table></div>
              <h4 style="margin:14px 0 6px;font-size:13px;color:#93c5fd;">DRAFT_V1 → DRAFT_V2 Değişiklik Özeti</h4>
              <ul style="padding-left:18px;font-size:12.5px;color:#cbd5e1;">
                ${(pr.v1_to_v2_changes||[]).map(c => `<li style="margin-bottom:4px;">${escHtml(c)}</li>`).join('')}
              </ul>
              <div style="margin-top:12px;font-size:12px;color:#f87171;">🔒 Protokol kilitleme ve gözlem başlatma butonları kasıtlı olarak devre dışıdır; ayrı operatör yetkisi gerekir.</div>
            </div>`;
        }

        else if (view === 'evidence') {
          const ev = d.evidence;
          const entries = ev.entries || [];
          const qVal = (document.getElementById('econ-ev-q')?.value || '').toLowerCase();
          const fDisp = (document.getElementById('econ-ev-disp')?.value || '');
          const filtered = entries.filter(e => {
            if (fDisp && !String(e.disposition || '').includes(fDisp)) return false;
            if (qVal && !String(e.strategy_identity || '').toLowerCase().includes(qVal) && !String(e.disposition || '').toLowerCase().includes(qVal)) return false;
            return true;
          });
          root.innerHTML = `
            <div class="econ-card">
              <h3>Ekonomik Araştırma Kanıt Kayıt Defteri (${escHtml(ev.registry_identity)} — ${entries.length} Kayıt)</h3>
              <div style="font-size:12px;color:#fbbf24;margin-bottom:10px;">Bilimsel Karar: <code>${escHtml(ev.verdict)}</code> | Otomatik strateji terfisi kapalıdır.</div>
              <div class="econ-filter-row">
                <input id="econ-ev-q" class="econ-input" type="text" placeholder="Strateji veya durum ara..." value="${escHtml(qVal)}">
                <select id="econ-ev-disp" class="econ-select">
                  <option value="">Tüm Durumlar</option>
                  <option value="ARCHIVED" ${fDisp==='ARCHIVED'?'selected':''}>Arşivlenenler (E1/E2/E3)</option>
                  <option value="FURTHER_OPTIMIZATION_STOPPED" ${fDisp==='FURTHER_OPTIMIZATION_STOPPED'?'selected':''}>Optimizasyonu Durdurulanlar (P2/P3)</option>
                  <option value="PASSIVE" ${fDisp==='PASSIVE'?'selected':''}>Pasif Referanslar</option>
                  <option value="DIAGNOSTICS" ${fDisp==='DIAGNOSTICS'?'selected':''}>Tanılama Referansları (E4/E5)</option>
                </select>
              </div>
              <div class="econ-table-wrap"><table class="econ-table">
                <thead><tr><th>Strateji</th><th>Sprint</th><th>Dönem</th><th>Net Getiri</th><th>Durum / Karar</th><th>Üretim Onayı</th></tr></thead>
                <tbody>${filtered.map(e => {
                  const nr = e.net_return_pct !== undefined ? `${e.net_return_pct}%` : (e.weekly_net_return_pct !== undefined ? `${e.weekly_net_return_pct}% (Haftalık)` : 'n/a');
                  return `<tr><td><code>${escHtml(e.strategy_identity)}</code></td><td>${escHtml(e.original_sprint)}</td><td>${escHtml(e.period)}</td><td>${escHtml(nr)}</td><td><span class="badge badge-frozen">${escHtml(e.disposition)}</span></td><td><span class="badge badge-danger">HAYIR</span></td></tr>`;
                }).join('')}</tbody>
              </table></div>
            </div>`;
          document.getElementById('econ-ev-q')?.addEventListener('input', () => renderView('evidence'));
          document.getElementById('econ-ev-disp')?.addEventListener('change', () => renderView('evidence'));
        }

        else if (view === 'readiness') {
          const dr = d.dataReadiness;
          const act = d.activation;
          const fmtTs = (iso) => {
            if (!iso) return '<span style="color:#64748b;">Beklemede</span>';
            try {
              const tz = (window.CBE_DISPLAY_TZ === 'UTC') ? 'UTC' : 'Europe/Istanbul';
              const sfx = tz === 'UTC' ? 'UTC' : 'TSİ';
              const dObj = new Date(iso);
              if (isNaN(dObj.getTime())) return escHtml(iso);
              return new Intl.DateTimeFormat('tr-TR', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }).format(dObj) + ' ' + sfx;
            } catch (e) { return escHtml(iso); }
          };
          root.innerHTML = `
            <div class="econ-card">
              <h3>Operasyonel Veri Altyapısı Hazırlığı (${escHtml(dr.collector_identity)})</h3>
              <div style="font-size:12px;color:#fbbf24;margin-bottom:10px;">
                Toplayıcı Aktif: <strong>${dr.collector_enabled ? 'EVET' : 'HAYIR'}</strong> |
                Ağ Erişimi: <strong>${dr.network_fetch_enabled ? 'AÇIK (Public Spot 1h)' : 'KAPALI'}</strong> |
                Isınma Durumu: <code>${escHtml(dr.warmup_status)}</code> (Portföy F en az ${dr.portfolio_f_min_contiguous_1h_candles} saatlik mum gerektirir) |
                Teklif (Bid/Ask) Altyapısı: <code>${escHtml(dr.quote_infrastructure_readiness || 'CONTRACT_DEFINED_INACTIVE_NOT_COLLECTING')}</code>
              </div>
              <div class="econ-table-wrap"><table class="econ-table">
                <thead><tr><th>Enstrüman</th><th>Veri Kaynağı</th><th>Toplayıcı Durumu</th><th>Son Başarılı Güncelleme</th><th>Son Kapanmış Mum</th><th>Veri Güncelliği</th><th>Eksik Mum</th><th>Başlangıç Veri Yeterliliği</th><th>Zamanlayıcı</th></tr></thead>
                <tbody>${(dr.instruments||[]).map(i => `<tr>
                  <td><strong>${escHtml(i.symbol)}</strong></td>
                  <td>${escHtml(i.data_source || 'Public Spot 1h')}</td>
                  <td><code>${escHtml(i.collector_status)}</code></td>
                  <td>${fmtTs(i.last_ingestion_utc)}</td>
                  <td>${fmtTs(i.latest_closed_candle_open_utc)}</td>
                  <td><code>${escHtml(i.freshness)}</code></td>
                  <td>${i.missing_interval_count === null || i.missing_interval_count === undefined ? '—' : escHtml(i.missing_interval_count)}</td>
                  <td>${i.warmup_ready?'<span class="badge badge-success">HAZIR</span>':'<span class="badge badge-warn">HAZIR DEĞİL</span>'}</td>
                  <td><code>${escHtml(i.scheduler_status || (i.activated ? 'ACTIVE_5M_CRON' : 'DISABLED'))}</code></td>
                </tr>`).join('')}</tbody>
              </table></div>
            </div>
            <div class="econ-card">
              <h3>Aktivasyon Hazırlık Matrisi — <span style="color:#f87171;">${escHtml(act.overall_status)}</span></h3>
              <div style="font-size:12px;color:#94a3b8;margin-bottom:10px;">Kilitli Bilimsel Kapılar (Seçenek B İzolasyonu): Kapı A <code>${escHtml(act.scientific_gates.Gate_A)}</code> | Kapı B <code>${escHtml(act.scientific_gates.Gate_B)}</code> | Kapı C <code>${escHtml(act.scientific_gates.Gate_C)}</code></div>
              <div class="econ-table-wrap"><table class="econ-table">
                <thead><tr><th>Kapı</th><th>Zorunlu Koşul</th><th>Hazır</th><th>Durum</th></tr></thead>
                <tbody>${(act.gates||[]).map(g => `<tr><td><code>${escHtml(g.id)}</code></td><td>${escHtml(g.name_tr)}</td><td>${g.met?'<span class="badge badge-success">EVET</span>':'<span class="badge badge-danger">HAYIR</span>'}</td><td><code>${escHtml(g.status)}</code></td></tr>`).join('')}</tbody>
              </table></div>
            </div>`;
        }
      }

      function initEconomicV17() {
        document.querySelectorAll('.econ-subbtn').forEach(btn => {
          btn.addEventListener('click', async () => {
            await loadEconomicData();
            renderView(btn.getAttribute('data-econ-view'));
          });
        });
        const activateIfSelected = async () => {
          if (window.location.hash === '#economic-platform') {
            await loadEconomicData();
            renderView(econState.activeView);
          }
        };
        window.addEventListener('hashchange', activateIfSelected);
        document.querySelectorAll('[data-tab="economic-platform"], [data-module="economic-platform"]').forEach(el => {
          el.addEventListener('click', async () => {
            await loadEconomicData();
            renderView(econState.activeView);
          });
        });
        activateIfSelected();
      }

      if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initEconomicV17);
      } else {
        initEconomicV17();
      }
    })();
    """
