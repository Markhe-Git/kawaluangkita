/* ==========================================================================
   KawalUangKita — Logika Interaktif Terpadu Berbasis REST API & MySQL
   Mengintegrasikan Beranda (index.html) dan Jelajah Belanja (jelajah.html)
   dengan data dinamis dari /api/* serta paginasi server-side 50 item/halaman.
   ========================================================================== */

const ITEMS_PER_DETAIL_PAGE = 50;
const PROJECTS_PER_TABLE_PAGE = 20;

const API_BASE_URL = (() => {
  if (typeof window.KAWALUANGKITA_API_URL === 'string' && window.KAWALUANGKITA_API_URL.trim()) {
    return window.KAWALUANGKITA_API_URL.trim().replace(/\/+$/, '');
  }
  const stored = localStorage.getItem('kuk_api_url');
  if (stored && stored.trim()) {
    return stored.trim().replace(/\/+$/, '');
  }
  const isLocalStaticPort =
    window.location.protocol === 'file:' ||
    ((window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1') &&
      window.location.port !== '3001' &&
      window.location.port !== '');
  // Gunakan same-origin relative path ('') saat di-host di Vercel atau port 3001
  return isLocalStaticPort ? 'http://localhost:3001' : '';
})();

const state = {
  theme: localStorage.getItem('kuk_theme') || 'navy',
  region: localStorage.getItem('kuk_region') || 'jakarta',
  activeSector: 'pendidikan',
  statusFilter: 'all',
  jelajahQuery: '',
  projectsPage: 1,
  activeProjectId: null,
  detailPage: 1,
  // Cache ringan untuk wilayah aktif dari API
  regionData: null,
  sectors: [],
  radarWaspada: [],
  projectsResult: { total: 0, page: 1, limit: PROJECTS_PER_TABLE_PAGE, totalPages: 1, projects: [] },
  apiOnline: true,
};

let projectsAbortController = null;
let detailAbortController = null;
let searchDebounceTimer = null;

const els = {
  mainContent: document.querySelector('.main-content'),
  regionSelect: document.getElementById('region-select'),
  themeToggleBtn: document.getElementById('theme-toggle-btn'),
  themeToggleLabel: document.getElementById('theme-toggle-label'),
  homeSearchForm: document.getElementById('home-search-form'),
  homeSearchInput: document.getElementById('home-search-input'),
  homeClearBtn: document.getElementById('home-clear-btn'),
  metricsGrid: document.getElementById('metrics-grid'),
  summaryRegionLabel: document.getElementById('summary-region-label'),
  summaryList: document.getElementById('summary-list'),
  homeSectorsList: document.getElementById('home-sectors-list'),
  redflagGrid: document.getElementById('redflag-grid'),
  jelajahSearch: document.getElementById('jelajah-search'),
  jelajahRegionBadge: document.getElementById('jelajah-region-badge'),
  sectorTabsGrid: document.getElementById('sector-tabs-grid'),
  donutTotalVal: document.getElementById('donut-total-val'),
  donutSvg: document.querySelector('.donut-svg'),
  donutLegend: document.querySelector('.donut-legend'),
  donutCenterYr: document.querySelector('.donut-center-yr'),
  activeSectorHeading: document.getElementById('active-sector-heading'),
  projectCountBadge: document.getElementById('project-count-badge'),
  tableResultsMeta: document.getElementById('table-results-meta'),
  projectsTableBody: document.getElementById('projects-table-body'),
  allSectorsModal: document.getElementById('all-sectors-modal'),
  modalSectorSearch: document.getElementById('modal-sector-search'),
  modalSectorsGrid: document.getElementById('modal-sectors-grid'),
  detailModal: document.getElementById('project-detail-modal'),
  detailModalSector: document.getElementById('detail-modal-sector'),
  detailModalTitle: document.getElementById('detail-modal-title'),
  detailModalBody: document.getElementById('detail-modal-body'),
};

function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function sanitizeSummaryHtml(html) {
  // Hanya mengizinkan tag penekanan aman <strong> dan <em> dari summary_json
  const escaped = escapeHtml(html);
  return escaped
    .replace(/&lt;strong&gt;/gi, '<strong>')
    .replace(/&lt;\/strong&gt;/gi, '</strong>')
    .replace(/&lt;em&gt;/gi, '<em>')
    .replace(/&lt;\/em&gt;/gi, '</em>');
}

function applyTheme(theme) {
  state.theme = theme;
  localStorage.setItem('kuk_theme', theme);
  document.body.classList.toggle('theme-teal', theme === 'teal');
  if (els.themeToggleLabel) {
    els.themeToggleLabel.textContent = theme === 'navy' ? 'Tema Navy' : 'Publik Bersih';
  }
}

function showApiStatusBanner(message) {
  if (!els.mainContent) return;
  let banner = document.getElementById('api-status-banner');
  if (!banner) {
    banner = document.createElement('div');
    banner.id = 'api-status-banner';
    banner.className = 'container';
    els.mainContent.insertBefore(banner, els.mainContent.firstChild);
  }
  const targetUrl = API_BASE_URL || window.location.origin;
  banner.innerHTML = `
    <div class="api-status-banner" role="alert">
      <div class="api-status-banner__content">
        <span class="material-symbols-outlined api-status-banner__icon" aria-hidden="true">cloud_off</span>
        <div>
          <strong>Server Backend API Belum Terhubung</strong><br />
          <span>${escapeHtml(message)} Pastikan MySQL aktif dan jalankan server API (<code>cd backend &amp;&amp; npm start</code>) pada <code>${escapeHtml(targetUrl)}</code>.</span>
        </div>
      </div>
      <button type="button" class="btn btn-secondary" id="retry-api-btn" style="height:2.25rem;padding:0 0.9rem;font-size:0.8rem;">
        <span class="material-symbols-outlined icon-sm" aria-hidden="true">refresh</span>
        <span>Coba Hubungkan Lagi</span>
      </button>
    </div>
  `;
  const retryBtn = document.getElementById('retry-api-btn');
  if (retryBtn) {
    retryBtn.addEventListener('click', () => {
      initPageData();
    });
  }
}

function hideApiStatusBanner() {
  const banner = document.getElementById('api-status-banner');
  if (banner) banner.remove();
}

async function fetchJson(endpoint, { signal } = {}) {
  const url = `${API_BASE_URL}${endpoint}`;
  const response = await fetch(url, {
    method: 'GET',
    headers: { Accept: 'application/json' },
    signal,
  });
  if (!response.ok) {
    let errText = `HTTP ${response.status}`;
    try {
      const errBody = await response.json();
      if (errBody && errBody.error) errText = errBody.error;
    } catch {
      // Abaikan kegagalan parsing JSON error
    }
    throw new Error(errText);
  }
  return response.json();
}

function renderBerandaLoading() {
  if (els.metricsGrid) {
    els.metricsGrid.innerHTML = [1, 2, 3]
      .map(
        () => `
        <article class="skeleton-card" aria-busy="true">
          <div class="skeleton-line skeleton-line--sm"></div>
          <div class="skeleton-line skeleton-line--lg"></div>
          <div class="skeleton-line"></div>
          <div class="skeleton-line skeleton-line--sm"></div>
        </article>
      `
      )
      .join('');
  }
  if (els.homeSectorsList) {
    els.homeSectorsList.innerHTML = `
      <div class="loading-state-box">
        <span class="loading-spinner" aria-hidden="true"></span>
        <span>Memuat realisasi sektor APBD dari database MySQL...</span>
      </div>
    `;
  }
  if (els.redflagGrid) {
    els.redflagGrid.innerHTML = `
      <div class="loading-state-box" style="grid-column:1 / -1;">
        <span class="loading-spinner" aria-hidden="true"></span>
        <span>Memindai Radar Waspada &amp; perbandingan harga Inaproc...</span>
      </div>
    `;
  }
}

function renderProjectsLoading() {
  if (!els.projectsTableBody) return;
  els.projectsTableBody.innerHTML = `
    <tr>
      <td colspan="6">
        <div class="loading-state-box">
          <span class="loading-spinner" aria-hidden="true"></span>
          <span>Mengambil daftar paket pengadaan dari database...</span>
        </div>
      </td>
    </tr>
  `;
}

function renderBeranda() {
  if (!els.metricsGrid || !state.regionData) return;
  const reg = state.regionData;

  els.metricsGrid.innerHTML = (reg.metrics || [])
    .map((m) => {
      const bar =
        m.progress !== null && m.progress !== undefined
          ? `<div class="metric-progress-track"><div class="metric-progress-fill" style="width:${Number(m.progress)}%"></div></div>`
          : '';
      return `
        <article class="metric-card">
          <div class="metric-top">
            <span class="metric-label">${escapeHtml(m.label)}</span>
            <div class="metric-icon-box" aria-hidden="true">
              <span class="material-symbols-outlined">${escapeHtml(m.icon)}</span>
            </div>
          </div>
          <div class="metric-value-row">
            <span class="metric-value">${escapeHtml(m.value)}</span>
            <span class="metric-unit">${escapeHtml(m.unit)}</span>
          </div>
          ${bar}
          <p class="metric-desc">${escapeHtml(m.desc)}</p>
          <div class="metric-foot">${escapeHtml(m.foot)}</div>
        </article>
      `;
    })
    .join('');

  if (els.summaryRegionLabel) els.summaryRegionLabel.textContent = reg.label;
  if (els.summaryList) {
    els.summaryList.innerHTML = (reg.summary || [])
      .map((item) => `<li>${sanitizeSummaryHtml(item)}</li>`)
      .join('');
  }

  if (els.homeSectorsList) {
    els.homeSectorsList.innerHTML = state.sectors
      .slice(0, 5)
      .map(
        (s) => `
        <div class="sector-prog-item">
          <div class="sector-prog-head">
            <span class="sector-prog-name">
              <span class="material-symbols-outlined icon-sm icon-navy" aria-hidden="true">${escapeHtml(s.icon)}</span>
              ${escapeHtml(s.fullName)}
            </span>
            <div class="sector-prog-nums">
              <span>Rencana: <strong>${escapeHtml(s.plan)}</strong></span>
              <span>Terpakai: <strong>${escapeHtml(s.actual)} (${Number(s.pct)}%)</strong></span>
              <span>${escapeHtml(s.statusText)}</span>
            </div>
          </div>
          <div class="sector-bar-track">
            <div class="sector-bar-fill ${escapeHtml(s.barClass)}" style="width:${Number(s.pct)}%"></div>
          </div>
          <span class="meta-muted">Fokus: ${escapeHtml(s.focus)}</span>
        </div>
      `
      )
      .join('');
  }

  if (els.redflagGrid) {
    if (!state.radarWaspada || state.radarWaspada.length === 0) {
      els.redflagGrid.innerHTML = `
        <div class="info-callout" style="grid-column:1 / -1;">
          <span class="material-symbols-outlined icon-sm" aria-hidden="true">check_circle</span>
          <p>Belum ada paket berindikasi selisih harga mencolok pada wilayah ini.</p>
        </div>
      `;
      return;
    }

    els.redflagGrid.innerHTML = state.radarWaspada
      .map(
        (rf) => {
          const pillCls = rf.status === 'flag' ? 'status-pill--flag' : rf.status === 'dicek' ? 'status-pill--dicek' : 'status-pill--wajar';
          return `
        <article class="redflag-card">
          <div class="redflag-banner">
            <span class="status-pill ${pillCls}">${escapeHtml(rf.badge)}</span>
            <h3 class="redflag-title">${escapeHtml(rf.title)}</h3>
          </div>
          <div class="redflag-body">
            <div class="meta-muted"><strong>${escapeHtml(rf.agency)}</strong></div>
            <div class="price-clash-box">
              <div class="price-row"><span>Nilai HPS / Kontrak:</span><span class="${rf.diffPct > 10 ? 'text-flag' : 'text-ok'}">${escapeHtml(rf.apbdPrice)}</span></div>
              <div class="price-row"><span>Pagu / Acuan LKPP:</span><span class="text-ok">${escapeHtml(rf.lkppPrice)}</span></div>
              <div class="price-row"><span>Selisih Indikasi:</span><span class="${rf.diffPct > 10 ? 'text-flag' : 'text-ok'}">${escapeHtml(rf.diff)}</span></div>
            </div>
            <p class="metric-desc">${escapeHtml(rf.desc)}</p>
            <a href="jelajah.html?sector=${encodeURIComponent(rf.sectorId)}" class="btn btn-secondary redflag-cta">
              <span>Lihat Rincian &amp; Bukti LKPP</span>
              <span class="material-symbols-outlined icon-sm" aria-hidden="true">arrow_forward</span>
            </a>
          </div>
        </article>
      `;
        }
      )
      .join('');
  }
}

function renderDonutChart() {
  if (!state.regionData || !state.sectors.length) return;
  if (els.donutTotalVal) els.donutTotalVal.textContent = state.regionData.totalText;
  if (els.donutCenterYr) els.donutCenterYr.textContent = `TA ${state.regionData.fiscalYear || 2025}`;

  const colors = ['#1e3a8a', '#3b82f6', '#f59e0b', '#8b5cf6', '#f97316', '#94a3b8'];
  const sorted = [...state.sectors].sort((a, b) => (b.sharePct || 0) - (a.sharePct || 0));
  const top5 = sorted.slice(0, 5);
  const top5Sum = top5.reduce((acc, s) => acc + (s.sharePct || 0), 0);
  const othersPct = Math.max(0, Number((100 - top5Sum).toFixed(1)));

  const slices = [
    ...top5.map((s, idx) => ({ label: s.name, pct: s.sharePct || 0, color: colors[idx] })),
    { label: 'Lainnya', pct: othersPct, color: colors[5] },
  ];

  const circumference = 2 * Math.PI * 62; // ~389.56
  if (els.donutSvg) {
    let offset = 0;
    const circles = slices.map((sl) => {
      const dash = (sl.pct / 100) * circumference;
      const gap = Math.max(0, circumference - dash);
      const circle = `<circle cx="80" cy="80" r="62" fill="none" stroke="${sl.color}" stroke-width="22" stroke-dasharray="${dash.toFixed(2)} ${gap.toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}"></circle>`;
      offset += dash;
      return circle;
    });
    els.donutSvg.innerHTML = `<circle cx="80" cy="80" r="62" fill="none" stroke="#eff4ff" stroke-width="22"></circle>${circles.join('')}`;
  }

  if (els.donutLegend) {
    els.donutLegend.innerHTML = slices
      .map(
        (sl) =>
          `<div class="donut-legend-item"><span class="dot" style="background:${sl.color}"></span> ${escapeHtml(sl.label)} (${String(sl.pct).replace('.', ',')}%)</div>`
      )
      .join('');
  }
}

function renderSectorTabs() {
  if (!els.sectorTabsGrid) return;
  const featured = state.sectors.filter((s) => s.featured);
  els.sectorTabsGrid.innerHTML = featured
    .map(
      (s) => `
      <button type="button" class="sector-tab ${state.activeSector === s.id ? 'is-active' : ''}" data-sector="${escapeHtml(s.id)}">
        <div class="sector-tab-emoji">${escapeHtml(s.emoji)}</div>
        <span class="sector-tab-name">${escapeHtml(s.name)}</span>
        <span class="sector-tab-sum">${escapeHtml(s.budget)}</span>
      </button>
    `
    )
    .join('');

  els.sectorTabsGrid.querySelectorAll('.sector-tab').forEach((tab) => {
    tab.addEventListener('click', () => {
      state.activeSector = tab.dataset.sector;
      state.jelajahQuery = '';
      state.projectsPage = 1;
      if (els.jelajahSearch) els.jelajahSearch.value = '';
      renderSectorTabs();
      loadProjectsFromApi();
    });
  });
}

function renderTablePagination(total, page, totalPages) {
  const tablePanel = els.projectsTableBody ? els.projectsTableBody.closest('.panel-card') : null;
  if (!tablePanel) return;

  let pagEl = document.getElementById('projects-table-pagination');
  if (totalPages <= 1) {
    if (pagEl) pagEl.remove();
    return;
  }

  if (!pagEl) {
    pagEl = document.createElement('div');
    pagEl.id = 'projects-table-pagination';
    pagEl.className = 'table-pagination-bar';
    tablePanel.appendChild(pagEl);
  }

  const startItem = (page - 1) * PROJECTS_PER_TABLE_PAGE + 1;
  const endItem = Math.min(page * PROJECTS_PER_TABLE_PAGE, total);

  pagEl.innerHTML = `
    <span class="meta-muted">Menampilkan <strong>${startItem}–${endItem}</strong> dari <strong>${total}</strong> paket proyek</span>
    <div style="display:flex;align-items:center;gap:0.4rem;">
      <button type="button" class="btn btn-secondary" id="projects-prev-page" ${page <= 1 ? 'disabled' : ''} style="height:2rem;padding:0 0.7rem;font-size:0.75rem;">&larr; Sebelumnya</button>
      <span class="badge-pill badge-pill--soft">Hal. ${page} / ${totalPages}</span>
      <button type="button" class="btn btn-secondary" id="projects-next-page" ${page >= totalPages ? 'disabled' : ''} style="height:2rem;padding:0 0.7rem;font-size:0.75rem;">Berikutnya &rarr;</button>
    </div>
  `;

  const prev = document.getElementById('projects-prev-page');
  const next = document.getElementById('projects-next-page');
  if (prev) {
    prev.addEventListener('click', () => {
      if (state.projectsPage > 1) {
        state.projectsPage -= 1;
        loadProjectsFromApi();
      }
    });
  }
  if (next) {
    next.addEventListener('click', () => {
      if (state.projectsPage < totalPages) {
        state.projectsPage += 1;
        loadProjectsFromApi();
      }
    });
  }
}

function renderProjectsTable() {
  if (!els.projectsTableBody) return;
  const q = state.jelajahQuery.trim();
  const sectorObj = state.sectors.find((s) => s.id === state.activeSector) || state.sectors[0];
  const { total, page, totalPages, projects } = state.projectsResult;

  if (els.activeSectorHeading) {
    els.activeSectorHeading.textContent = q
      ? `Hasil Pencarian: "${q}"`
      : `Rincian Paket Proyek Sektor ${sectorObj ? sectorObj.name : state.activeSector}`;
  }

  if (els.projectCountBadge) {
    els.projectCountBadge.textContent = `${total} Proyek Terpantau`;
  }
  if (els.tableResultsMeta) {
    els.tableResultsMeta.textContent = q
      ? `Hasil pencarian "${q}" di seluruh sektor`
      : `Menampilkan ${projects.length} dari ${total} paket pada sektor ${sectorObj ? sectorObj.name : state.activeSector}`;
  }

  if (projects.length === 0) {
    els.projectsTableBody.innerHTML = `
      <tr>
        <td colspan="6" class="col-center" style="padding: 2rem;">
          Belum ada paket pengadaan yang cocok dengan filter saat ini. Coba pilih status "Semua" atau hapus kata kunci pencarian.
        </td>
      </tr>
    `;
    renderTablePagination(0, 1, 1);
    return;
  }

  const startNo = (page - 1) * PROJECTS_PER_TABLE_PAGE;
  els.projectsTableBody.innerHTML = projects
    .map((p, idx) => {
      const pillClass =
        p.status === 'flag' ? 'status-pill--flag' : p.status === 'dicek' ? 'status-pill--dicek' : 'status-pill--wajar';
      return `
        <tr>
          <td class="col-no"><strong>${startNo + idx + 1}</strong></td>
          <td>
            <div class="pkg-name">${escapeHtml(p.title)}</div>
            <div class="pkg-sub">${escapeHtml(p.desc)} • <span style="color:#475569;font-weight:600;">${Number(p.itemCount)} item rincian</span></div>
          </td>
          <td class="col-right"><strong>${escapeHtml(p.contractText)}</strong></td>
          <td>
            <div class="pkg-name">${escapeHtml(p.vendor)}</div>
            <div class="pkg-sub">${escapeHtml(p.tenderId)}</div>
          </td>
          <td class="col-center">
            <span class="status-pill ${pillClass}">${escapeHtml(p.statusLabel)}</span>
          </td>
          <td class="col-center">
            <button type="button" class="btn btn-secondary open-project-detail" data-project-id="${p.id}" style="height:2rem;padding:0 0.75rem;font-size:0.75rem;">
              Rincian
            </button>
          </td>
        </tr>
      `;
    })
    .join('');

  els.projectsTableBody.querySelectorAll('.open-project-detail').forEach((btn) => {
    btn.addEventListener('click', () => {
      openProjectDetailModal(btn.dataset.projectId, 1);
    });
  });

  renderTablePagination(total, page, totalPages);
}

async function loadProjectsFromApi() {
  if (!els.projectsTableBody) return;
  if (projectsAbortController) projectsAbortController.abort();
  projectsAbortController = new AbortController();

  renderProjectsLoading();

  const params = new URLSearchParams({
    region: state.region,
    status: state.statusFilter,
    page: String(state.projectsPage),
    limit: String(PROJECTS_PER_TABLE_PAGE),
  });

  const q = state.jelajahQuery.trim();
  if (q) {
    params.set('q', q);
  } else if (state.activeSector) {
    params.set('sector', state.activeSector);
  }

  try {
    const data = await fetchJson(`/api/projects?${params.toString()}`, {
      signal: projectsAbortController.signal,
    });
    state.projectsResult = data;
    state.apiOnline = true;
    hideApiStatusBanner();
    renderProjectsTable();
  } catch (err) {
    if (err.name === 'AbortError') return;
    state.apiOnline = false;
    showApiStatusBanner(err.message);
    els.projectsTableBody.innerHTML = `
      <tr>
        <td colspan="6" class="col-center" style="padding: 2rem; color: var(--flag-text);">
          Gagal memuat data proyek dari server API (${escapeHtml(err.message)}).
        </td>
      </tr>
    `;
  }
}

function renderJelajah() {
  if (!els.projectsTableBody || !state.regionData) return;
  if (els.jelajahRegionBadge) {
    els.jelajahRegionBadge.textContent = `Menampilkan Data ${state.regionData.label}`;
  }
  renderDonutChart();
  renderSectorTabs();
  loadProjectsFromApi();
}

function openAllSectorsModal(filterText = '') {
  if (!els.allSectorsModal || !els.modalSectorsGrid) return;
  const q = filterText.trim().toLowerCase();
  const list = state.sectors.filter(
    (s) => !q || s.fullName.toLowerCase().includes(q) || s.focus.toLowerCase().includes(q) || s.name.toLowerCase().includes(q)
  );

  if (list.length === 0) {
    els.modalSectorsGrid.innerHTML = `
      <div class="meta-muted" style="grid-column:1 / -1;padding:1.5rem;text-align:center;">
        ${state.sectors.length === 0 ? 'Data sektor belum dimuat dari server backend.' : 'Tidak ada sektor yang cocok dengan kata kunci pencarian.'}
      </div>
    `;
    els.allSectorsModal.hidden = false;
    return;
  }

  els.modalSectorsGrid.innerHTML = list
    .map(
      (s) => `
      <button type="button" class="modal-sector-card" data-sector="${escapeHtml(s.id)}">
        <div>
          <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;">
            <span style="font-size:1.5rem;line-height:1;">${escapeHtml(s.emoji)}</span>
            <span class="badge-pill badge-pill--soft">${escapeHtml(s.tag)}</span>
          </div>
          <strong style="display:block;margin-top:0.5rem;font-size:0.95rem;color:#0f172a;">${escapeHtml(s.fullName)}</strong>
          <span class="meta-muted modal-sector-focus">${escapeHtml(s.focus)}</span>
        </div>

        <div class="modal-sector-progress">
          <div class="modal-sector-progress-top">
            <span>Cair: <strong>${escapeHtml(s.actual)}</strong> / ${escapeHtml(s.plan)}</span>
            <span><strong>${Number(s.pct)}%</strong> • ${escapeHtml(s.statusText)}</span>
          </div>
          <div class="sector-bar-track" role="progressbar" aria-valuenow="${Number(s.pct)}" aria-valuemin="0" aria-valuemax="100">
            <div class="sector-bar-fill ${escapeHtml(s.barClass)}" style="width:${Number(s.pct)}%"></div>
          </div>
        </div>
      </button>
    `
    )
    .join('');

  els.modalSectorsGrid.querySelectorAll('.modal-sector-card').forEach((card) => {
    card.addEventListener('click', () => {
      const targetSector = card.dataset.sector;
      els.allSectorsModal.hidden = true;
      if (els.projectsTableBody) {
        state.activeSector = targetSector;
        state.jelajahQuery = '';
        state.projectsPage = 1;
        if (els.jelajahSearch) els.jelajahSearch.value = '';
        renderSectorTabs();
        loadProjectsFromApi();
      } else {
        window.location.href = `jelajah.html?sector=${encodeURIComponent(targetSector)}`;
      }
    });
  });

  els.allSectorsModal.hidden = false;
}

async function openProjectDetailModal(projectId, page = 1) {
  if (!els.detailModal || !els.detailModalBody) return;
  if (detailAbortController) detailAbortController.abort();
  detailAbortController = new AbortController();

  state.activeProjectId = projectId;
  state.detailPage = page;

  if (els.detailModalSector) els.detailModalSector.textContent = 'Memuat Rincian Paket...';
  if (els.detailModalTitle) els.detailModalTitle.textContent = 'Mengambil Data dari Database MySQL';
  els.detailModalBody.innerHTML = `
    <div class="loading-state-box">
      <span class="loading-spinner" aria-hidden="true"></span>
      <span>Memuat rincian item &amp; perbandingan harga Inaproc (Halaman ${page})...</span>
    </div>
  `;
  els.detailModal.hidden = false;

  try {
    const data = await fetchJson(
      `/api/projects/${encodeURIComponent(projectId)}/items?page=${page}&limit=${ITEMS_PER_DETAIL_PAGE}`,
      { signal: detailAbortController.signal }
    );
    const { project: proj, pagination, items } = data;
    const { totalItems, totalPages, page: currentPage, startIndex, endIndex } = pagination;
    state.detailPage = currentPage;

    if (els.detailModalSector) {
      els.detailModalSector.textContent = `${proj.tenderId} • ${proj.vendor}`;
    }
    if (els.detailModalTitle) {
      els.detailModalTitle.textContent = proj.title;
    }

    const rowOffset = Math.max(0, startIndex - 1);
    const itemRows = items
      .map(
        (it, idx) => `
        <tr>
          <td class="col-no">${rowOffset + idx + 1}</td>
          <td><div class="pkg-name">${escapeHtml(it.name)}</div><div class="pkg-sub">${escapeHtml(it.spec)}</div></td>
          <td class="col-center">${Number(it.qty).toLocaleString('id-ID')}</td>
          <td class="col-right"><strong>${escapeHtml(it.apbd)}</strong></td>
          <td class="col-right">${escapeHtml(it.inaproc)}</td>
          <td class="col-center">
            <span class="status-pill ${it.status === 'flag' ? 'status-pill--flag' : it.status === 'dicek' ? 'status-pill--dicek' : 'status-pill--wajar'}">${escapeHtml(it.diff)}</span>
          </td>
        </tr>
      `
      )
      .join('');

    const paginationHtml =
      totalPages > 1
        ? `
        <div class="detail-pagination" style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:0.75rem;margin-top:0.85rem;padding:0.65rem 0.9rem;background:#f8fafc;border:1px solid #e2e8f0;border-radius:0.75rem;">
          <span class="meta-muted">
            Menampilkan <strong>${startIndex}–${endIndex}</strong> dari <strong>${totalItems}</strong> item (Maks. ${ITEMS_PER_DETAIL_PAGE} item/halaman)
          </span>
          <div style="display:flex;align-items:center;gap:0.4rem;">
            <button type="button" class="btn btn-secondary" id="detail-prev-page" ${currentPage <= 1 ? 'disabled' : ''} style="height:2rem;padding:0 0.7rem;font-size:0.75rem;">
              &larr; Sebelumnya
            </button>
            <span class="badge-pill badge-pill--soft">Hal. ${currentPage} / ${totalPages}</span>
            <button type="button" class="btn btn-secondary" id="detail-next-page" ${currentPage >= totalPages ? 'disabled' : ''} style="height:2rem;padding:0 0.7rem;font-size:0.75rem;">
              Berikutnya &rarr;
            </button>
          </div>
        </div>
      `
        : `
        <div style="margin-top:0.65rem;text-align:right;">
          <span class="meta-muted">Menampilkan seluruh <strong>${totalItems}</strong> item rincian (Batas paginasi: ${ITEMS_PER_DETAIL_PAGE} item/halaman)</span>
        </div>
      `;

    els.detailModalBody.innerHTML = `
      <div class="detail-kv-grid">
        <div><span class="detail-k">Total Pagu Kontrak</span><span class="detail-v">${escapeHtml(proj.contractText)}</span></div>
        <div><span class="detail-k">Estimasi Acuan Inaproc</span><span class="detail-v">${escapeHtml(proj.benchmarkText)}</span></div>
      </div>
      <div class="table-scroll" style="max-height: 360px; overflow-y: auto;">
        <table class="audit-table">
          <thead>
            <tr>
              <th class="col-no">No</th>
              <th>Nama Barang &amp; Spek (KAK)</th>
              <th class="col-center">Qty</th>
              <th class="col-right">Harga APBD</th>
              <th class="col-right">Harga Inaproc</th>
              <th class="col-center">Status &amp; Selisih</th>
            </tr>
          </thead>
          <tbody>${itemRows}</tbody>
        </table>
      </div>
      ${paginationHtml}
      <div class="info-callout">
        <span class="material-symbols-outlined icon-sm" aria-hidden="true">verified_user</span>
        <p><strong>Sumber Data Resmi &amp; Kepatuhan Hukum:</strong> Terverifikasi silang melalui ${escapeHtml(proj.sourcePortal || 'LPSE, SIRUP LKPP, E-Katalog Inaproc, Smart APBD, DJPK Kemenkeu')} sesuai keterbukaan UU KIP (UU No. 14/2008) serta penyaringan privasi UU PDP (UU No. 27/2022).</p>
      </div>
    `;

    const prevBtn = document.getElementById('detail-prev-page');
    const nextBtn = document.getElementById('detail-next-page');
    if (prevBtn) {
      prevBtn.addEventListener('click', () => {
        if (state.detailPage > 1) openProjectDetailModal(projectId, state.detailPage - 1);
      });
    }
    if (nextBtn) {
      nextBtn.addEventListener('click', () => {
        if (state.detailPage < totalPages) openProjectDetailModal(projectId, state.detailPage + 1);
      });
    }
  } catch (err) {
    if (err.name === 'AbortError') return;
    els.detailModalBody.innerHTML = `
      <div class="info-callout" style="border-color: var(--flag-border); background: var(--flag-bg-soft);">
        <span class="material-symbols-outlined icon-sm" aria-hidden="true">error</span>
        <p>Gagal memuat rincian proyek dari server API: <strong>${escapeHtml(err.message)}</strong></p>
      </div>
    `;
  }
}

async function exportAuditCsv() {
  const params = new URLSearchParams({ region: state.region });
  if (state.statusFilter && state.statusFilter !== 'all') {
    params.set('status', state.statusFilter);
  }
  const q = state.jelajahQuery.trim();
  if (q) {
    params.set('q', q);
  } else if (els.projectsTableBody && state.activeSector) {
    params.set('sector', state.activeSector);
  }

  const url = `${API_BASE_URL}/api/export/csv?${params.toString()}`;
  try {
    const resp = await fetch(url);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const blob = await resp.blob();
    const objectUrl = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = objectUrl;
    a.download = `audit-apbd-${state.region}-2025.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(objectUrl);
  } catch (err) {
    showApiStatusBanner(`Gagal mengunduh CSV dinamis (${err.message}).`);
  }
}

async function initPageData() {
  renderBerandaLoading();
  if (els.projectsTableBody) renderProjectsLoading();

  try {
    const summaryData = await fetchJson(`/api/regions/${encodeURIComponent(state.region)}/summary`);
    state.regionData = summaryData.region;
    state.sectors = summaryData.sectors || [];
    state.radarWaspada = summaryData.radarWaspada || [];
    state.apiOnline = true;
    hideApiStatusBanner();

    if (paramSector && state.sectors.some((s) => s.id === paramSector)) {
      state.activeSector = paramSector;
    }

    renderBeranda();
    renderJelajah();
  } catch (err) {
    state.apiOnline = false;
    showApiStatusBanner(err.message);
    if (els.metricsGrid) {
      els.metricsGrid.innerHTML = '';
    }
    if (els.homeSectorsList) {
      els.homeSectorsList.innerHTML = `<p class="meta-muted">Menunggu koneksi ke backend API untuk menampilkan 12 sektor APBD.</p>`;
    }
    if (els.redflagGrid) {
      els.redflagGrid.innerHTML = '';
    }
    if (els.projectsTableBody) {
      els.projectsTableBody.innerHTML = `
        <tr>
          <td colspan="6" class="col-center" style="padding: 2rem; color: var(--flag-text);">
            Backend API tidak terjangkau. Jalankan server API terlebih dahulu untuk melihat daftar paket pengadaan.
          </td>
        </tr>
      `;
    }
  }
}

// ==========================================================================
// Event Listeners & Inisialisasi Multi-Halaman
// ==========================================================================
applyTheme(state.theme);

const urlParams = new URLSearchParams(window.location.search);
const paramSector = urlParams.get('sector');
const paramQuery = urlParams.get('q');

if (paramSector) {
  state.activeSector = paramSector;
}
if (paramQuery) {
  state.jelajahQuery = paramQuery;
  if (els.jelajahSearch) els.jelajahSearch.value = paramQuery;
}

if (els.regionSelect) {
  const validOptions = Array.from(els.regionSelect.options).map((opt) => opt.value);
  if (validOptions.includes(state.region)) {
    els.regionSelect.value = state.region;
  } else {
    state.region = 'jakarta';
  }
  els.regionSelect.addEventListener('change', (e) => {
    state.region = e.target.value;
    state.projectsPage = 1;
    localStorage.setItem('kuk_region', state.region);
    initPageData();
  });
}

if (els.themeToggleBtn) {
  els.themeToggleBtn.addEventListener('click', () => {
    applyTheme(state.theme === 'navy' ? 'teal' : 'navy');
  });
}

if (els.homeSearchInput && els.homeClearBtn) {
  els.homeSearchInput.addEventListener('input', (e) => {
    els.homeClearBtn.hidden = e.target.value.length === 0;
  });
  els.homeClearBtn.addEventListener('click', () => {
    els.homeSearchInput.value = '';
    els.homeClearBtn.hidden = true;
    els.homeSearchInput.focus();
  });
}

if (els.homeSearchForm && els.homeSearchInput) {
  els.homeSearchForm.addEventListener('submit', (e) => {
    e.preventDefault();
    const query = els.homeSearchInput.value.trim();
    window.location.href = query ? `jelajah.html?q=${encodeURIComponent(query)}` : 'jelajah.html';
  });
}

document.querySelectorAll('.quick-chip, .chip-btn').forEach((chip) => {
  chip.addEventListener('click', (e) => {
    if (chip.tagName === 'A') return;
    e.preventDefault();
    const query = chip.dataset.query || chip.textContent.trim();
    window.location.href = `jelajah.html?q=${encodeURIComponent(query)}`;
  });
});

if (els.jelajahSearch) {
  els.jelajahSearch.addEventListener('input', (e) => {
    state.jelajahQuery = e.target.value;
    state.projectsPage = 1;
    clearTimeout(searchDebounceTimer);
    searchDebounceTimer = setTimeout(() => {
      loadProjectsFromApi();
    }, 250);
  });
}

document.querySelectorAll('.filter-pill').forEach((pill) => {
  pill.addEventListener('click', () => {
    document.querySelectorAll('.filter-pill').forEach((x) => x.classList.remove('is-active'));
    pill.classList.add('is-active');
    state.statusFilter = pill.dataset.status || 'all';
    state.projectsPage = 1;
    loadProjectsFromApi();
  });
});

document.querySelectorAll('#open-all-sectors-home, #open-all-sectors-btn, #open-all-sectors-jelajah').forEach((btn) => {
  btn.addEventListener('click', () => openAllSectorsModal(''));
});

if (els.modalSectorSearch) {
  els.modalSectorSearch.addEventListener('input', (e) => {
    openAllSectorsModal(e.target.value);
  });
}

document.querySelectorAll('#download-csv-btn, #export-csv-btn, #modal-export-btn').forEach((btn) => {
  btn.addEventListener('click', exportAuditCsv);
});

document.addEventListener('click', (e) => {
  const closeTrigger = e.target.closest('[data-close-modal]');
  if (closeTrigger) {
    const targetId = closeTrigger.getAttribute('data-close-modal');
    const modalEl = document.getElementById(targetId);
    if (modalEl) modalEl.hidden = true;
    return;
  }

  const genericCloseBtn = e.target.closest('.modal-close, .close-modal-btn, [aria-label*="Tutup"]');
  if (genericCloseBtn) {
    const parentModal = genericCloseBtn.closest('[role="dialog"], .modal-backdrop, .modal');
    if (parentModal) parentModal.hidden = true;
    return;
  }

  if (e.target.classList && e.target.classList.contains('modal-backdrop')) {
    e.target.hidden = true;
  }
});

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    if (els.allSectorsModal) els.allSectorsModal.hidden = true;
    if (els.detailModal) els.detailModal.hidden = true;
  }
});

initPageData();
