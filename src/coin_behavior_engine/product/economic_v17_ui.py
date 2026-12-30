"""Dashboard V17 — Ekonomik Yönetim (Unified Active/Inactive Option-B-Isolated UI).

Sprint 72.3: All 10 functional Turkish views powered by the single authoritative
read-only operational state projection (/api/economic/v1/*):
1. Ekonomik Genel Bakış
2. Sanal Portföyler (6 portfolio detail views)
3. Sanal İşlemler
4. Varlık Dağılımı
5. Risk Analizi
6. Performans Karşılaştırması (Geçmiş Araştırma vs İleriye Dönük Gözlem)
7. İşlem Maliyetleri
8. Gözlem Protokolü (Effective Locked Protocol + Historical Drafts)
9. Ekonomik Araştırma Kanıtları (18 preserved registry records)
10. Veri Altyapısı ve Sistem Güvenliği (Data readiness + 14-gate Readiness Matrix)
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
      background: rgba(16, 185, 129, 0.10);
      border: 1px solid rgba(16, 185, 129, 0.40);
      border-radius: 8px;
      padding: 14px 16px;
      margin-bottom: 14px;
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      flex-wrap: wrap;
      gap: 10px;
    }
    .econ-banner.econ-banner-warn {
      background: rgba(245, 158, 11, 0.12);
      border-color: rgba(245, 158, 11, 0.42);
    }
    .econ-banner.econ-banner-danger {
      background: rgba(239, 68, 68, 0.12);
      border-color: rgba(239, 68, 68, 0.45);
    }
    .econ-scope-bar {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin-bottom: 14px;
      font-size: 11px;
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
      padding: 7px 11px;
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
      min-width: 0;
    }
    .econ-kpi-label { font-size: 11px; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.4px; }
    .econ-kpi-val { font-size: 18px; font-weight: 800; margin-top: 4px; font-family: var(--font-mono); color: #fff; word-break: break-word; }
    .econ-kpi-sub { font-size: 11.5px; color: var(--text-dim); margin-top: 5px; line-height: 1.4; }
    .econ-card {
      background: var(--card-bg);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 16px;
      margin-bottom: 16px;
      min-width: 0;
    }
    .econ-card h3 { font-size: 15px; margin-bottom: 10px; color: #f8fafc; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
    .econ-table-wrap { width: 100%; overflow-x: auto; }
    .econ-table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
    .econ-table th, .econ-table td {
      text-align: left;
      padding: 8px 10px;
      border-bottom: 1px solid var(--border);
      vertical-align: top;
    }
    .econ-table th { color: var(--text-muted); font-weight: 700; font-size: 11px; text-transform: uppercase; white-space: nowrap; }
    .econ-table td { word-break: break-word; }
    .econ-empty {
      background: #0d1322;
      border: 1px dashed #334155;
      border-radius: 8px;
      padding: 18px;
      text-align: center;
      color: var(--text-muted);
      font-size: 13px;
      line-height: 1.5;
    }
    .econ-progress-track {
      background: #0f172a;
      border: 1px solid var(--border);
      border-radius: 6px;
      height: 10px;
      width: 100%;
      overflow: hidden;
      margin-top: 8px;
    }
    .econ-progress-fill {
      height: 100%;
      background: linear-gradient(90deg, #10b981, #3b82f6);
      transition: width 0.3s ease;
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
    .econ-details {
      margin-top: 12px;
      background: #0b1120;
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 8px 12px;
      font-size: 12px;
      color: #94a3b8;
    }
    .econ-details summary { cursor: pointer; font-weight: 600; color: #cbd5e1; }
    .econ-code-wrap { font-size: 11px; word-break: break-all; }
    """


def render_v17_economic_html() -> str:
    return """
    <section id="module-economic-platform" class="tab-content" aria-label="Ekonomik Yönetim Platformu V17">
      <div id="econ-v17-shared-banner" class="econ-banner econ-banner-warn">
        <div>
          <strong style="color:#fbbf24;">Ekonomik Yönetim Platformu V17 — Operasyonel durum yükleniyor...</strong>
          <div style="font-size:12px;color:#cbd5e1;margin-top:2px;">
            Gerçek para kullanılmamaktadır. Gerçek ticaret kalıcı olarak yasaktır.
          </div>
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          <span class="badge badge-danger">GERÇEK TİCARET: YASAK</span>
          <span class="badge badge-frozen">KORUNAN SONUÇLAR KISITLI</span>
        </div>
      </div>

      <div id="econ-v17-scope-bar" class="econ-scope-bar" aria-label="Yönetişim Kapsam Özeti"></div>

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
        refreshTimer: null,
        reqSeq: 0,
        lastSyncUtc: null,
        networkStale: false,
      };

      function escHtml(v) {
        return String(v === null || v === undefined ? '' : v)
          .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
      }

      function getDisplayTz() {
        return (window.CBE_DISPLAY_TZ === 'UTC') ? 'UTC' : 'Europe/Istanbul';
      }

      function fmtTs(iso, emptyLabel) {
        if (!iso) return `<span style="color:#64748b;">${escHtml(emptyLabel || 'Henüz oluşmadı')}</span>`;
        try {
          const tz = getDisplayTz();
          const sfx = tz === 'UTC' ? 'UTC' : 'TSİ';
          const dObj = new Date(iso);
          if (isNaN(dObj.getTime())) return escHtml(iso);
          const formatted = new Intl.DateTimeFormat('tr-TR', {
            timeZone: tz,
            year: 'numeric', month: '2-digit', day: '2-digit',
            hour: '2-digit', minute: '2-digit', second: '2-digit',
            hour12: false,
          }).format(dObj);
          return `${escHtml(formatted)} ${sfx}`;
        } catch (e) {
          return escHtml(iso);
        }
      }

      function fmtProtected(st, val) {
        if (val !== null && val !== undefined) return escHtml(val);
        const label = (st && st.protected_fields_access_label_tr) || 'Durum doğrulanamadı';
        const isRestr = st && st.protected_fields_access_state === 'RESTRICTED_BY_OPTION_B';
        const clr = isRestr ? '#93c5fd' : '#94a3b8';
        return `<span style="color:${clr};">${escHtml(label)}</span>`;
      }

      function fmtHoursTr(h) {
        if (h === null || h === undefined) return '—';
        const num = Number(h);
        if (isNaN(num)) return escHtml(h);
        return num.toLocaleString('tr-TR', { maximumFractionDigits: 2 }) + ' saat';
      }

      function renderSharedHeader() {
        const banner = document.getElementById('econ-v17-shared-banner');
        const scopeBar = document.getElementById('econ-v17-scope-bar');
        const st = econState.data.status;
        if (!banner || !st) return;

        const isActive = !!st.paper_observation_active;
        const isDanger = st.campaign_lifecycle_state === 'INTEGRITY_REVIEW_REQUIRED' || st.campaign_lifecycle_state === 'DATA_UNAVAILABLE';
        banner.className = 'econ-banner ' + (isDanger ? 'econ-banner-danger' : (isActive ? '' : 'econ-banner-warn'));

        const titleColor = isDanger ? '#f87171' : (isActive ? '#34d399' : '#fbbf24');
        const titleText = isActive
          ? 'AKTİF BİLİMSEL SİMÜLASYON GÖZLEMİ'
          : (st.campaign_state_tr || 'Durum doğrulanamadı').toUpperCase();
        const descText = isActive
          ? 'Altı bağımsız sanal portföy, kilitli bilimsel protokol kapsamında gerçek piyasa verileriyle gözlemlenmektedir. Gerçek para kullanılmamaktadır.'
          : (isDanger
              ? 'Operasyonel veri veya kayıt bütünlüğü doğrulanamadı. Korunan sonuçlar gizli tutulmaktadır.'
              : 'İleriye dönük sanal portföy gözlemi aktif değildir. Gerçek para kullanılmamaktadır ve gerçek ticaret yasaktır.');

        const obsBadgeCls = isActive ? 'badge-success' : (isDanger ? 'badge-danger' : 'badge-warn');
        const obsShort = isActive ? 'Aktif' : (st.campaign_lifecycle_state === 'PAUSED' ? 'Duraklatıldı' : (st.campaign_lifecycle_state === 'AWAITING_FINAL_EVALUATION' || st.campaign_lifecycle_state === 'COMPLETED' ? 'Tamamlandı' : (isDanger ? 'Doğrulanamadı' : 'Başlatılmadı')));
        const protoShort = st.protocol_locked ? `${escHtml(st.protocol_version || 'V6.1')} — Kilitli` : `${escHtml(st.protocol_version || 'V6.1')} — Kilitsiz`;
        const schedBadgeCls = st.scheduler_healthy ? 'badge-success' : (st.scheduler_state === 'DELAYED' ? 'badge-warn' : 'badge-danger');
        const staleWarn = econState.networkStale ? `<span class="badge badge-warn">Bağlantı gecikmeli (Son: ${fmtTs(econState.lastSyncUtc)})</span>` : '';

        banner.innerHTML = `
          <div>
            <strong style="color:${titleColor};font-size:14px;">${escHtml(titleText)}</strong>
            <div style="font-size:12.5px;color:#cbd5e1;margin-top:3px;line-height:1.4;">${escHtml(descText)}</div>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
            <span class="badge ${obsBadgeCls}">Gözlem: ${escHtml(obsShort)}</span>
            <span class="badge ${st.protocol_locked ? 'badge-success' : 'badge-frozen'}">Protokol: ${protoShort}</span>
            <span class="badge badge-danger">Gerçek ticaret: Yasak</span>
            <span class="badge ${schedBadgeCls}">${escHtml(st.scheduler_status_tr || 'Zamanlayıcı doğrulanamadı')}</span>
            <span class="badge badge-frozen">Korunan sonuçlar kısıtlı</span>
            ${staleWarn}
          </div>`;

        if (scopeBar && st.governance_scope_labels_tr) {
          const g = st.governance_scope_labels_tr;
          scopeBar.innerHTML = `
            <span class="badge badge-frozen">${escHtml(g.predictive_model)}</span>
            <span class="badge badge-frozen">${escHtml(g.live_authorization)}</span>
            <span class="badge ${isActive ? 'badge-success' : 'badge-warn'}">${escHtml(g.paper_observation)}</span>
            <span class="badge badge-danger">${escHtml(g.real_trading)}</span>
            <span class="badge badge-frozen">${escHtml(g.predictive_worker)}</span>`;
        }
      }

      async function loadEconomicData(force) {
        if (econState.loaded && !force) return;
        const seq = ++econState.reqSeq;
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
        try {
          const results = await Promise.all(eps.map(async ([k, url]) => {
            const r = await fetch(url, { cache: 'no-store' });
            if (!r.ok) throw new Error('HTTP_' + r.status);
            return [k, await r.json()];
          }));
          if (seq !== econState.reqSeq) return; // Discard stale out-of-order response
          results.forEach(([k, val]) => { econState.data[k] = val; });
          econState.loaded = true;
          econState.networkStale = false;
          econState.lastSyncUtc = (econState.data.status && econState.data.status.state_as_of_utc) || new Date().toISOString();
          renderSharedHeader();
        } catch (err) {
          if (seq !== econState.reqSeq) return;
          econState.networkStale = true;
          if (!econState.loaded) {
            econState.data.status = {
              campaign_lifecycle_state: 'DATA_UNAVAILABLE',
              campaign_state_tr: 'Veri geçici olarak kullanılamıyor',
              paper_observation_active: false,
              protocol_locked: false,
              protocol_version: 'Bilinmiyor',
              scheduler_status_tr: 'Zamanlayıcı durumu doğrulanamadı',
              protected_fields_access_state: 'DATA_UNAVAILABLE',
              protected_fields_access_label_tr: 'Veri şu anda kullanılamıyor',
            };
          }
          renderSharedHeader();
        }
      }

      function renderView(view) {
        econState.activeView = view;
        document.querySelectorAll('.econ-subbtn[data-econ-view]').forEach(b => {
          b.classList.toggle('active', b.getAttribute('data-econ-view') === view);
        });
        const root = document.getElementById('econ-v17-content');
        if (!root) return;
        const d = econState.data;
        if (!d.status) { root.innerHTML = '<div class="econ-empty">Veri yükleniyor...</div>'; return; }
        renderSharedHeader();
        const st = d.status;

        if (view === 'overview') {
          const ports = (d.portfolios && d.portfolios.portfolios) || [];
          const act = d.activation || {};
          const isInit = !!st.balances_initialized;
          const capLabel = isInit ? 'Başlangıç Sanal Sermayesi' : 'Planlanan Sanal Sermaye';
          const portTitle = isInit ? `${st.initialized_portfolio_count || 6} Bağımsız Sanal Portföy` : '6 Planlanan Sanal Portföy (Başlatılmadı)';
          const progPct = st.observation_progress_pct !== null && st.observation_progress_pct !== undefined ? Math.max(0, Math.min(100, Number(st.observation_progress_pct))) : 0;
          const hbAgeStr = st.scheduler_heartbeat_age_seconds !== null && st.scheduler_heartbeat_age_seconds !== undefined ? `${Math.round(st.scheduler_heartbeat_age_seconds)} sn önce` : '—';

          root.innerHTML = `
            <div class="econ-grid">
              <div class="econ-kpi">
                <div class="econ-kpi-label">Gözlem Durumu</div>
                <div class="econ-kpi-val" style="font-size:15px;color:${st.paper_observation_active ? '#34d399' : '#fbbf24'};">${escHtml(st.campaign_state_tr)}</div>
                <div class="econ-kpi-sub">Kampanya: <code>${escHtml(st.campaign_id || 'Oluşturulmadı')}</code></div>
              </div>
              <div class="econ-kpi">
                <div class="econ-kpi-label">${escHtml(capLabel)}</div>
                <div class="econ-kpi-val">60.000 USDT</div>
                <div class="econ-kpi-sub">${st.initialized_portfolio_count || 0}/6 bağımsız sanal portföy × 10.000 USDT</div>
              </div>
              <div class="econ-kpi">
                <div class="econ-kpi-label">Takvimsel Gözlem Aralığı (4.320 saat)</div>
                <div class="econ-kpi-val" style="font-size:14px;">${fmtHoursTr(st.elapsed_hours)} / ${fmtHoursTr(st.remaining_hours)}</div>
                <div class="econ-kpi-sub">Başlangıç: ${fmtTs(st.observation_start_utc)}<br>Bitiş: ${fmtTs(st.observation_end_utc)}</div>
              </div>
              <div class="econ-kpi">
                <div class="econ-kpi-label">Zamanlayıcı Sağlığı (${st.scheduler_expected_interval_seconds || 60} sn)</div>
                <div class="econ-kpi-val" style="font-size:14px;color:${st.scheduler_healthy ? '#34d399' : '#fbbf24'};">${escHtml(st.scheduler_status_tr)}</div>
                <div class="econ-kpi-sub">Son Kalp Atışı: ${fmtTs(st.last_scheduler_heartbeat_utc)} (${escHtml(hbAgeStr)})</div>
              </div>
              <div class="econ-kpi">
                <div class="econ-kpi-label">Planlı Takvim</div>
                <div class="econ-kpi-val" style="font-size:13px;">Sonraki Değerlendirme</div>
                <div class="econ-kpi-sub">168s Değerlendirme: ${fmtTs(st.next_scheduled_review_utc)}<br>Günlük Değerleme: ${fmtTs(st.next_daily_valuation_utc)}</div>
              </div>
              <div class="econ-kpi">
                <div class="econ-kpi-label">Hazırlık &amp; Depolama</div>
                <div class="econ-kpi-val" style="font-size:14px;">${escHtml(act.satisfied_gate_count ?? st.satisfied_gate_count ?? 0)}/14 Karşılandı</div>
                <div class="econ-kpi-sub">Ertelenen: ${escHtml(act.deferred_gate_count ?? 1)}/14 · Engelleyici: ${escHtml(act.blocking_gate_count ?? 0)}<br>Kalıcı yerel veri deposu · Yedekleme devre dışı</div>
              </div>
            </div>

            ${isInit ? `
            <div class="econ-card">
              <h3>Takvimsel Gözlem İlerlemesi (%${progPct.toLocaleString('tr-TR', { maximumFractionDigits: 2 })})</h3>
              <div style="font-size:12px;color:#94a3b8;">Yalnızca 4.320 saatlik sabit takvim süresini gösterir; kârlılık, veri kapsamı veya istatistiksel yeterlilik anlamına gelmez.</div>
              <div class="econ-progress-track"><div class="econ-progress-fill" style="width:${progPct}%;"></div></div>
            </div>` : ''}

            <div class="econ-card">
              <h3>${escHtml(portTitle)}</h3>
              <div class="econ-table-wrap">
                <table class="econ-table">
                  <thead><tr><th>Portföy</th><th>Onaylı Politika</th><th>Başlangıç Sermayesi</th><th>Durum</th><th>Değerlendirme Sıklığı</th><th>Bilimsel Erişim</th></tr></thead>
                  <tbody>
                    ${ports.map(p => `<tr>
                      <td><a href="#economic-platform" class="econ-port-link" data-pid="${escHtml(p.portfolio_id)}" style="color:#60a5fa;text-decoration:none;font-weight:600;">${escHtml(p.short_nav_label_tr || p.display_name_tr)}</a></td>
                      <td><code>${escHtml(p.policy_ref)}</code></td>
                      <td>10.000 USDT</td>
                      <td><span class="badge ${p.balances_initialized ? 'badge-success' : 'badge-warn'}">${escHtml(p.observation_state_tr)}</span></td>
                      <td>${escHtml(p.rebalance_schedule)}</td>
                      <td>${fmtProtected(st, null)}</td>
                    </tr>`).join('')}
                  </tbody>
                </table>
              </div>
            </div>

            <div class="econ-card">
              <h3>İleriye Dönük Performans Sonuçları</h3>
              <div class="econ-empty">
                ${st.campaign_exists
                  ? '<strong>Bilimsel performans sonuçları koruma altında.</strong><br>Gözlem aktif olarak devam etmektedir. Getiri, kâr-zarar ve karşılaştırmalı performans sonuçları kilitli bilimsel protokol gereğince şu aşamada gösterilmemektedir.'
                  : 'İleriye dönük sanal portföy gözlemi henüz başlatılmadığı için canlı performans verisi bulunmamaktadır.'}
              </div>
            </div>`;

          root.querySelectorAll('.econ-port-link').forEach(a => a.addEventListener('click', (e) => {
            e.preventDefault();
            econState.selectedPortfolioId = a.getAttribute('data-pid');
            renderView('portfolios');
          }));
        }

        else if (view === 'portfolios') {
          const ports = (d.portfolios && d.portfolios.portfolios) || [];
          const sel = ports.find(p => p.portfolio_id === econState.selectedPortfolioId) || ports[0];
          root.innerHTML = `
            <div class="econ-filter-row">
              ${ports.map(p => `<button class="econ-subbtn ${sel && p.portfolio_id === sel.portfolio_id ? 'active' : ''}" data-pick-port="${escHtml(p.portfolio_id)}" type="button">${escHtml(p.short_nav_label_tr || p.portfolio_id)}</button>`).join('')}
            </div>
            ${sel ? `
            <div class="econ-card">
              <h3>${escHtml(sel.display_name_tr)} <span class="badge ${sel.balances_initialized ? 'badge-success' : 'badge-warn'}">${escHtml(sel.observation_state_tr)}</span></h3>
              <p style="color:#cbd5e1;font-size:13px;margin-bottom:12px;">${escHtml(sel.description_tr)}</p>
              <div class="econ-table-wrap">
                <table class="econ-table">
                  <tbody>
                    <tr><th>${sel.balances_initialized ? 'Başlangıç Sanal Sermayesi' : 'Planlanan Sermaye'}</th><td>10.000 USDT</td><th>Defter Başlatma Durumu</th><td>${sel.balances_initialized ? '<span class="badge badge-success">Başlatıldı</span>' : '<span class="badge badge-warn">Henüz başlatılmadı</span>'}</td></tr>
                    <tr><th>Kampanya Kimliği</th><td><code>${escHtml(sel.campaign_id || 'Oluşturulmadı')}</code></td><th>Gözlem Başlangıcı</th><td>${fmtTs(sel.observation_start_utc)}</td></tr>
                    <tr><th>Değerlendirme Politikası</th><td>${escHtml(sel.rebalance_schedule)}</td><th>Sonraki Planlı Değerlendirme</th><td>${sel.rebalance_applicable ? fmtTs(sel.next_scheduled_review_utc, 'Henüz planlanmadı') : '<span style="color:#94a3b8;">Bu portföy için uygulanmaz</span>'}</td></tr>
                    <tr><th>Yürürlükteki Protokol</th><td>${escHtml(sel.protocol_version_label_tr)}</td><th>Bilimsel Erişim</th><td>${fmtProtected(st, null)}</td></tr>
                    <tr><th>Güncel Özsermaye / K-Z / Düşüş</th><td>${fmtProtected(st, sel.current_equity_usdt)}</td><th>Gerçekleşen Dağılım &amp; Maliyetler</th><td>${escHtml(sel.actual_allocation_label_tr)}</td></tr>
                  </tbody>
                </table>
              </div>
              ${sel.rebalance_applicable ? '<div style="margin-top:8px;font-size:12px;color:#94a3b8;">ℹ️ Planlı 168 saatlik değerlendirme, yalnızca hedef ağırlıktan 5 yüzde puanı (0,05) mutlak sapma aşıldığında işlem üretir; her değerlendirme işlemle sonuçlanmak zorunda değildir.</div>' : ''}
              ${sel.target_weights_note_tr ? `<div style="margin-top:8px;font-size:12px;color:#fbbf24;">ℹ️ ${escHtml(sel.target_weights_note_tr)}</div>` : ''}
              <details class="econ-details">
                <summary>Teknik Kimlikler ve Politika Hash Bilgileri</summary>
                <div style="margin-top:8px;line-height:1.6;">
                  <div><strong>Portföy Kimliği:</strong> <code>${escHtml(sel.portfolio_id)}</code></div>
                  <div><strong>Politika Referansı:</strong> <code>${escHtml(sel.policy_ref)}</code></div>
                  <div><strong>Kaynak Protokol:</strong> <code>${escHtml(sel.protocol_reference)}</code></div>
                  <div><strong>Resmî Kilit Kimliği:</strong> <code>${escHtml(sel.formal_lock_id || 'Kilitli değil')}</code></div>
                  <div><strong>Politika SHA-256:</strong> <code class="econ-code-wrap">${escHtml(sel.policy_implementation_sha256)}</code></div>
                </div>
              </details>
            </div>` : ''}`;
          root.querySelectorAll('[data-pick-port]').forEach(btn => btn.addEventListener('click', () => {
            econState.selectedPortfolioId = btn.getAttribute('data-pick-port');
            renderView('portfolios');
          }));
        }

        else if (view === 'transactions') {
          const tx = d.transactions || {};
          root.innerHTML = `
            <div class="econ-card">
              <h3>Sanal İşlemler Defteri (Salt Okunur — Manuel Emir Girişi Yok)</h3>
              <div class="econ-empty">
                <strong>${escHtml(tx.empty_state_tr || 'Sanal işlem kayıtları bilimsel koruma altında.')}</strong>
                ${tx.detail_note_tr ? `<div style="margin-top:8px;">${escHtml(tx.detail_note_tr)}</div>` : ''}
              </div>
              ${st.campaign_exists ? `
              <div class="econ-grid" style="margin-top:14px;">
                <div class="econ-kpi"><div class="econ-kpi-label">Olay Deposu Bütünlüğü</div><div class="econ-kpi-val" style="font-size:15px;color:${st.integrity_valid ? '#34d399' : '#f87171'};">${st.integrity_valid ? 'Doğrulandı' : 'İnceleme gerekli'}</div><div class="econ-kpi-sub">SQLite WAL + Hash Zinciri</div></div>
                <div class="econ-kpi"><div class="econ-kpi-label">Başlangıç Dağıtım Süreci</div><div class="econ-kpi-val" style="font-size:15px;">${escHtml(st.initial_allocation_operational_state === 'COMPLETE' ? 'Tamamlandı' : st.initial_allocation_operational_state)}</div><div class="econ-kpi-sub">Bireysel fiyat ve miktarlar kısıtlı</div></div>
                <div class="econ-kpi"><div class="econ-kpi-label">Kampanya ve Zamanlayıcı</div><div class="econ-kpi-val" style="font-size:14px;">${escHtml(st.campaign_state_tr)}</div><div class="econ-kpi-sub">${escHtml(st.scheduler_status_tr)}</div></div>
              </div>` : ''}
            </div>`;
        }

        else if (view === 'allocation') {
          const ports = (d.portfolios && d.portfolios.portfolios) || [];
          const colors = { USDT_RESERVE: '#64748b', BTCUSDT: '#f59e0b', ETHUSDT: '#3b82f6', SOLUSDT: '#8b5cf6', BNBUSDT: '#10b981', DYNAMIC_RISKY_POOL: '#06b6d4' };
          const realNote = st.campaign_exists
            ? 'Gerçekleşen dağılım bilimsel protokol kapsamında kısıtlı. Aşağıda yalnızca protokoldeki onaylı statik hedef dağılımlar gösterilmektedir; hedef dağılım güncel portföy bakiyesi anlamına gelmez.'
            : 'Gözlem başlatılmadı. Aşağıda yalnızca protokoldeki hedef dağılım kuralları gösterilmektedir.';
          root.innerHTML = `
            <div class="econ-card">
              <h3>Protokoldeki Hedef Dağılım vs Gerçekleşen Dağılım</h3>
              <div style="font-size:12.5px;color:#93c5fd;margin-bottom:14px;">ℹ️ ${escHtml(realNote)}</div>
              ${ports.map(p => {
                const segs = Object.entries(p.target_weights).filter(([,v]) => v !== null && v > 0);
                return `<div style="margin-bottom:14px;padding-bottom:10px;border-bottom:1px solid var(--border);">
                  <div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:6px;font-size:13px;">
                    <strong>${escHtml(p.display_name_tr)}</strong>
                    <span style="color:#94a3b8;font-size:11.5px;">Protokoldeki hedef dağılım: ${segs.map(([k,v]) => `${k}: %${(v*100).toFixed(0)}`).join(' | ')}</span>
                  </div>
                  <div class="econ-bar-track">
                    ${segs.map(([k,v]) => `<div style="width:${(v*100).toFixed(1)}%;background:${colors[k]||'#3b82f6'};" title="Hedef ${k}: %${(v*100).toFixed(0)}"></div>`).join('')}
                  </div>
                  <div style="font-size:11.5px;color:#94a3b8;margin-top:5px;">Gerçekleşen dağılım: <strong>${escHtml(p.actual_allocation_label_tr)}</strong></div>
                </div>`;
              }).join('')}
            </div>`;
        }

        else if (view === 'risk') {
          const rk = d.risk || {};
          root.innerHTML = `
            <div class="econ-card">
              <h3>C. Korunan Aktif Gözlem Risk Ölçümleri</h3>
              <div class="econ-empty">
                <strong>${escHtml(rk.message_tr || 'İleriye dönük risk ölçümleri bilimsel koruma altında.')}</strong><br>
                Güncel maksimum düşüş, gerçekleşen volatilite, Sharpe oranı ve risk sıralamaları gözlem süresince gösterilmez (sıfır olarak uydurulmaz).
              </div>
            </div>
            <div class="econ-card">
              <h3>A. Onaylı Yapısal Portföy Risk Özellikleri</h3>
              <div class="econ-table-wrap"><table class="econ-table">
                <thead><tr><th>Portföy</th><th>Hedef Nakit Rezervi</th><th>Tekil Riskli Varlık Tavanı</th><th>Değerlendirme Politikası</th></tr></thead>
                <tbody>${(rk.static_policy_constraints||[]).map(c => `<tr><td><strong>${escHtml(c.short_nav_label_tr || c.portfolio_id)}</strong></td><td>%${(c.target_reserve*100).toFixed(0)}</td><td>%${(c.max_single_risky_cap*100).toFixed(0)}</td><td>${escHtml(c.rebalance_schedule)}</td></tr>`).join('')}</tbody>
              </table></div>
            </div>`;
        }

        else if (view === 'performance') {
          const perf = d.performance || {};
          const hist = perf.historical_research || {};
          const prosp = perf.prospective_paper_observation || {};
          root.innerHTML = `
            <div class="econ-card">
              <h3>A. Geçmiş Araştırma Sonuçları <span class="badge badge-frozen">Tarihsel Kanıt</span></h3>
              <div style="font-size:12px;color:#fbbf24;margin-bottom:10px;">⚠️ ${escHtml(hist.series_note_tr)} | Bilimsel Sonuç: <strong>${escHtml(hist.verdict_tr || 'İstikrarlı ek ekonomik değer gösterilemedi.')}</strong></div>
              <div class="econ-table-wrap"><table class="econ-table">
                <thead><tr><th>Portföy</th><th>Takvim</th><th>Net Getiri</th><th>Maks. Düşüş</th><th>Sharpe</th><th>Toplam Maliyet</th><th>İstatistiksel Kabul</th></tr></thead>
                <tbody>${(hist.rows||[]).map(r => `<tr><td><code>${escHtml(r.portfolio)}</code></td><td>${escHtml(r.schedule)}</td><td>+%${r.net_return_pct.toFixed(2)}</td><td>%${r.max_drawdown_pct.toFixed(2)}</td><td>${r.sharpe.toFixed(3)}</td><td>${r.costs_usdt.toFixed(2)} USDT</td><td><span class="badge badge-warn">HAYIR (p ≥ 0,05)</span></td></tr>`).join('')}</tbody>
              </table></div>
              <details class="econ-details"><summary>Tarihsel Araştırma Teknik Kimliği</summary><div style="margin-top:6px;">Dönem: <code>${escHtml(hist.period_utc)}</code> | Maliyet: <code>${escHtml(hist.cost_assumption)}</code> | Karar: <code>${escHtml(hist.verdict)}</code></div></details>
            </div>
            <div class="econ-card">
              <h3>B. İleriye Dönük Sanal Portföy Gözlemi <span class="badge ${st.paper_observation_active ? 'badge-success' : 'badge-warn'}">${escHtml(prosp.lifecycle_label_tr || st.campaign_state_tr)}</span></h3>
              <div class="econ-empty">${escHtml(prosp.empty_state_tr)}</div>
              ${st.campaign_exists ? `
              <div style="margin-top:12px;font-size:12.5px;color:#cbd5e1;">
                <strong>Onaylı 5 Karşılaştırma Tasarımı (M = 5 Holm-Bonferroni — Sonuçlar gözlem sonunda ve ayrı yetkiyle açılır):</strong>
                <ul style="padding-left:18px;margin-top:6px;">
                  ${(prosp.approved_comparisons_design||[]).map(c => `<li><strong>${escHtml(c.id)} (${escHtml(c.pair)}):</strong> ${escHtml(c.description_tr)}</li>`).join('')}
                </ul>
              </div>` : ''}
            </div>`;
        }

        else if (view === 'costs') {
          const cs = d.costs || {};
          const a = cs.approved_execution_assumptions || {};
          const actC = cs.actual_cumulative_costs || {};
          root.innerHTML = `
            <div class="econ-card">
              <h3>A. Onaylı Yürütme Maliyeti Varsayımları</h3>
              <p style="font-size:12.5px;color:#cbd5e1;margin-bottom:10px;line-height:1.5;">ℹ️ ${escHtml(cs.disclaimer_tr)}</p>
              <div class="econ-grid">
                <div class="econ-kpi"><div class="econ-kpi-label">Komisyon (Yön Başına)</div><div class="econ-kpi-val">10 bps (${escHtml(a.commission_pct_tr || '%0,10')})</div><div class="econ-kpi-sub">Her geçerli alış veya satış yönü için</div></div>
                <div class="econ-kpi"><div class="econ-kpi-label">Ek Modellenmiş Kayma</div><div class="econ-kpi-val">5 bps (${escHtml(a.modeled_slippage_pct_tr || '%0,05')})</div><div class="econ-kpi-sub">Gözlenen bid/ask referansı ötesinde</div></div>
                <div class="econ-kpi"><div class="econ-kpi-label">Azami Yayılım Eşiği</div><div class="econ-kpi-val">50 bps (%0,50)</div><div class="econ-kpi-sub">Uygunluk eşiğidir; sabit komisyon değildir</div></div>
                <div class="econ-kpi"><div class="econ-kpi-label">Asgari İşlem &amp; Kısmi Dolum</div><div class="econ-kpi-val">10 USDT / Yok</div><div class="econ-kpi-sub">Kısmi dolum yasak; yayılım çift sayılmaz</div></div>
              </div>
              <div class="econ-table-wrap"><table class="econ-table">
                <thead><tr><th>Araştırma Senaryosu</th><th>Komisyon (bps)</th><th>Kayma (bps)</th><th>Asgari Tutar</th></tr></thead>
                <tbody>${Object.entries(cs.scenarios||{}).map(([k,v]) => `<tr><td><code>${escHtml(k)}</code></td><td>${escHtml(v.commission_bps)} bps</td><td>${escHtml(v.slippage_bps)} bps</td><td>${escHtml(v.min_notional_usdt)} USDT</td></tr>`).join('')}</tbody>
              </table></div>
            </div>
            <div class="econ-card">
              <h3>C. Gerçekleşen Aktif Gözlem Maliyetleri</h3>
              <div class="econ-empty"><strong>${escHtml(actC.message_tr || 'Gerçekleşen sanal işlem maliyetleri bilimsel koruma altında.')}</strong></div>
            </div>`;
        }

        else if (view === 'protocol') {
          const pr = d.protocol || {};
          root.innerHTML = `
            <div class="econ-card">
              <h3>Prospektif Gözlem Protokolü — ${escHtml(pr.effective_protocol_label_tr || st.protocol_version_label_tr)} <span class="badge ${pr.protocol_locked ? 'badge-success' : 'badge-warn'}">${pr.protocol_locked ? 'KİLİTLİ' : 'TASLAK'}</span></h3>
              <div class="econ-table-wrap"><table class="econ-table">
                <tbody>
                  <tr><th>Yürürlükteki Protokol</th><td><strong>${escHtml(pr.effective_protocol_label_tr)}</strong></td><th>Kaynak Protokol</th><td><code>${escHtml(pr.protocol_identity)}</code></td></tr>
                  <tr><th>Resmî Kilit Kimliği</th><td><code>${escHtml(pr.formal_lock_id || 'Kilitli değil')}</code></td><th>Kilit Zamanı</th><td>${fmtTs(pr.formal_lock_timestamp_utc, 'Kilitlenmedi')}</td></tr>
                  <tr><th>Kampanya Kimliği</th><td><code>${escHtml(pr.campaign_id || 'Oluşturulmadı')}</code></td><th>Sabit Gözlem Süresi</th><td>4.320 saat / 180 gün</td></tr>
                  <tr><th>Gözlem Başlangıcı</th><td>${fmtTs(pr.actual_observation_start_utc)}</td><th>Planlanan Gözlem Bitişi</th><td>${fmtTs(pr.actual_observation_end_utc)}</td></tr>
                  <tr><th>Yürütme Sözleşmesi</th><td>${escHtml(pr.execution_contract_approval)}</td><th>İstatistik Sözleşmesi</th><td>${escHtml(pr.statistical_contract_approval)}</td></tr>
                  <tr><th>Bilimsel İzolasyon</th><td>Seçenek B (${pr.protocol_locked ? 'Onaylı ve Aktif' : 'Beklemede'})</td><th>Depolama Yönetişimi</th><td>Kalıcı yerel veri deposu (Yedekleme operatör kararıyla ertelendi)</td></tr>
                </tbody>
              </table></div>
              <details class="econ-details">
                <summary>Teknik SHA-256 Özetleri ve Protokol Sürüm Geçmişi</summary>
                <div style="margin-top:8px;line-height:1.6;">
                  <div><strong>Yürürlükteki Protokol SHA-256:</strong> <code class="econ-code-wrap">${escHtml(pr.protocol_sha256 || '—')}</code></div>
                  <div style="margin-top:8px;"><strong>Protokol Sürüm Geçmişi:</strong></div>
                  <ul style="padding-left:18px;margin-top:4px;">
                    ${(pr.protocol_history||[]).map(h => `<li><strong>${escHtml(h.version)}</strong> (${escHtml(h.role)}): <code class="econ-code-wrap">${escHtml(h.sha256)}</code></li>`).join('')}
                  </ul>
                </div>
              </details>
              <div style="margin-top:12px;font-size:12px;color:#94a3b8;">🔒 Protokol kilitleme, sıfırlama veya yeniden başlatma kontrolleri tarayıcıdan kasıtlı olarak kapalıdır. Nihai bilimsel değerlendirme gözlem bitiminde ayrı yetki gerektirir.</div>
            </div>`;
        }

        else if (view === 'evidence') {
          const ev = d.evidence || {};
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
              <div style="font-size:12px;color:#fbbf24;margin-bottom:6px;">Bilimsel Karar: <strong>${escHtml(ev.verdict_tr || 'İstikrarlı ek ekonomik değer gösterilemedi.')}</strong> (<code>${escHtml(ev.verdict)}</code>)</div>
              <div style="font-size:12px;color:#94a3b8;margin-bottom:10px;">ℹ️ ${escHtml(ev.production_approval_scope_note_tr || '')}</div>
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
                <thead><tr><th>Strateji</th><th>Sprint</th><th>Dönem</th><th>Net Getiri</th><th>Durum / Karar</th><th>Gerçek Kullanım / Model Terfi Onayı</th></tr></thead>
                <tbody>${filtered.map(e => {
                  const nr = e.net_return_pct !== undefined ? `%${e.net_return_pct}` : (e.weekly_net_return_pct !== undefined ? `%${e.weekly_net_return_pct} (Haftalık)` : '—');
                  return `<tr><td><code>${escHtml(e.strategy_identity)}</code></td><td>${escHtml(e.original_sprint)}</td><td>${escHtml(e.period)}</td><td>${escHtml(nr)}</td><td><span class="badge badge-frozen">${escHtml(e.disposition)}</span></td><td><span class="badge badge-danger">HAYIR</span></td></tr>`;
                }).join('')}</tbody>
              </table></div>
            </div>`;
          document.getElementById('econ-ev-q')?.addEventListener('input', () => renderView('evidence'));
          document.getElementById('econ-ev-disp')?.addEventListener('change', () => renderView('evidence'));
        }

        else if (view === 'readiness') {
          const dr = d.dataReadiness || {};
          const act = d.activation || {};
          const ovColor = act.overall_status === 'OBSERVATION_ACTIVE' ? '#34d399' : '#f87171';
          const ovLabel = act.overall_status === 'OBSERVATION_ACTIVE' ? 'GÖZLEM AKTİF' : (act.overall_status || 'Doğrulanamadı');
          root.innerHTML = `
            <div class="econ-card">
              <h3>Operasyonel Veri Altyapısı ve Teklif Katmanı</h3>
              <div class="econ-grid">
                <div class="econ-kpi"><div class="econ-kpi-label">Çoklu Varlık Isınma</div><div class="econ-kpi-val" style="font-size:15px;">${escHtml(dr.common_contiguous_candle_count ?? '—')} Ortak 1s Mum</div><div class="econ-kpi-sub">Portföy F en az ${dr.portfolio_f_min_contiguous_1h_candles || 169} mum gerektirir</div></div>
                <div class="econ-kpi"><div class="econ-kpi-label">Teklif (Bid/Ask) Altyapısı</div><div class="econ-kpi-val" style="font-size:13.5px;color:#34d399;">${escHtml(dr.quote_infrastructure_label_tr || 'Karar anında çalışan teklif altyapısı')}</div><div class="econ-kpi-sub">${escHtml(dr.continuous_quote_label_tr || 'Sürekli teklif toplama kapalı')}</div></div>
                <div class="econ-kpi"><div class="econ-kpi-label">Son Veri Kontrolü</div><div class="econ-kpi-val" style="font-size:13px;">${fmtTs(dr.last_scheduled_execution_utc, 'Beklemede')}</div><div class="econ-kpi-sub">5 dakikalık toplayıcı (kapanış-duyarlı tazelik)</div></div>
                <div class="econ-kpi"><div class="econ-kpi-label">Depolama &amp; Yedekleme</div><div class="econ-kpi-val" style="font-size:13px;">Kalıcı Yerel Veri Deposu</div><div class="econ-kpi-sub">Yedekleme devre dışı · Bağımsız felaket kurtarma doğrulanmadı</div></div>
              </div>
              <div style="font-size:12px;color:#94a3b8;margin-bottom:10px;">ℹ️ ${escHtml(dr.freshness_semantics_note_tr || '')}</div>
              <div class="econ-table-wrap"><table class="econ-table">
                <thead><tr><th>Varlık</th><th>Kaynak</th><th>Son Veri Kontrolü</th><th>Son Kapanmış Mum</th><th>Tazelik</th><th>Eksik Mum</th><th>Isınma</th></tr></thead>
                <tbody>${(dr.instruments||[]).map(i => `<tr>
                  <td><strong>${escHtml(i.symbol)}</strong></td>
                  <td>${escHtml(i.data_source || 'Public Spot 1h')}</td>
                  <td>${fmtTs(i.last_ingestion_utc, 'Beklemede')}</td>
                  <td>${fmtTs(i.latest_closed_candle_open_utc, 'Beklemede')}</td>
                  <td><code>${escHtml(i.freshness)}</code></td>
                  <td>${i.missing_interval_count === null || i.missing_interval_count === undefined ? '—' : escHtml(i.missing_interval_count)}</td>
                  <td>${i.warmup_ready?'<span class="badge badge-success">HAZIR</span>':'<span class="badge badge-warn">HAZIR DEĞİL</span>'}</td>
                </tr>`).join('')}</tbody>
              </table></div>
            </div>
            <div class="econ-card">
              <h3>Hazırlık Matrisi — <span style="color:${ovColor};">${escHtml(ovLabel)}</span></h3>
              <div style="font-size:12.5px;color:#cbd5e1;margin-bottom:8px;">
                <strong>Karşılanan koşullar: ${escHtml(act.satisfied_gate_count ?? 0)}/14</strong> ·
                <strong>Ertelenen koşullar: ${escHtml(act.deferred_gate_count ?? 1)}/14</strong> ·
                <strong>Engelleyici koşullar: ${escHtml(act.blocking_gate_count ?? 0)}</strong>
              </div>
              <div style="font-size:12px;color:#94a3b8;margin-bottom:10px;">
                Sunucu veya disk kaybı durumunda bağımsız yedek bulunmadığından veri kaybı riski vardır.
                Kilitli Bilimsel Kapılar: Kapı A ${fmtTs(act.scientific_gates && act.scientific_gates.Gate_A)} | Kapı B ${fmtTs(act.scientific_gates && act.scientific_gates.Gate_B)} | Kapı C ${fmtTs(act.scientific_gates && act.scientific_gates.Gate_C)}
              </div>
              <div class="econ-table-wrap"><table class="econ-table">
                <thead><tr><th>Kapı</th><th>Koşul</th><th>Durum</th><th>Teknik Kanıt</th></tr></thead>
                <tbody>${(act.gates||[]).map(g => {
                  const badgeCls = g.met ? 'badge-success' : (g.deferred ? 'badge-warn' : 'badge-danger');
                  return `<tr><td><code>${escHtml(g.id)}</code></td><td>${escHtml(g.name_tr)}</td><td><span class="badge ${badgeCls}">${escHtml(g.status_tr || (g.met ? 'Karşılandı' : 'Bekliyor'))}</span></td><td><code>${escHtml(g.status)}</code></td></tr>`;
                }).join('')}</tbody>
              </table></div>
            </div>`;
        }
      }

      function syncRefreshLoop() {
        const isEconomicActive = (window.location.hash === '#economic-platform');
        if (isEconomicActive && !econState.refreshTimer) {
          econState.refreshTimer = window.setInterval(async () => {
            if (window.location.hash !== '#economic-platform') {
              window.clearInterval(econState.refreshTimer);
              econState.refreshTimer = null;
              return;
            }
            await loadEconomicData(true);
            renderView(econState.activeView);
          }, 60000);
        } else if (!isEconomicActive && econState.refreshTimer) {
          window.clearInterval(econState.refreshTimer);
          econState.refreshTimer = null;
        }
      }

      function initEconomicV17() {
        document.querySelectorAll('.econ-subbtn[data-econ-view]').forEach(btn => {
          btn.addEventListener('click', async () => {
            await loadEconomicData(false);
            renderView(btn.getAttribute('data-econ-view'));
          });
        });
        const activateIfSelected = async () => {
          syncRefreshLoop();
          if (window.location.hash === '#economic-platform') {
            await loadEconomicData(true);
            renderView(econState.activeView);
          }
        };
        window.addEventListener('hashchange', activateIfSelected);
        window.addEventListener('cbe-timezone-changed', () => {
          if (econState.loaded && window.location.hash === '#economic-platform') {
            renderView(econState.activeView);
          }
        });
        document.querySelectorAll('[data-tab="economic-platform"], [data-module="economic-platform"]').forEach(el => {
          el.addEventListener('click', async () => {
            await loadEconomicData(true);
            renderView(econState.activeView);
            syncRefreshLoop();
          });
        });
        document.addEventListener('change', (e) => {
          if (e.target && (e.target.id === 'tz-selector' || e.target.id === 'global-tz-select')) {
            if (econState.loaded && window.location.hash === '#economic-platform') {
              window.setTimeout(() => renderView(econState.activeView), 20);
            }
          }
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
