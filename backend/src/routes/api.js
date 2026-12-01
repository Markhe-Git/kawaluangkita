const express = require('express');
const { pool, testConnection } = require('../db');

const router = express.Router();

const VALID_REGION_RE = /^[a-z0-9_-]{2,32}$/i;
const VALID_SECTOR_RE = /^[a-z0-9_-]{2,32}$/i;
const VALID_STATUSES = new Set(['all', 'wajar', 'dicek', 'flag']);
const SECTOR_ORDER = [
  'pendidikan',
  'kesehatan',
  'infrastruktur',
  'bansos',
  'transportasi',
  'lingkungan',
  'perumahan',
  'pangan',
  'damkar',
  'naker',
  'dukcapil',
  'pariwisata',
];

function sanitizeSearchQuery(raw) {
  if (typeof raw !== 'string') return '';
  return raw.replace(/[\u0000-\u001F\u007F]/g, '').trim().slice(0, 120);
}

function parsePositiveInt(raw, fallback, min = 1, max = 100) {
  const num = Number.parseInt(raw, 10);
  if (!Number.isFinite(num) || num < min) return fallback;
  return Math.min(num, max);
}

function formatAmountPair(amount) {
  const val = Number(amount || 0);
  if (val >= 1e12) {
    const numStr = (val / 1e12).toFixed(2).replace(/\.?0+$/, '').replace('.', ',');
    return { value: `Rp${numStr}`, unit: 'Triliun' };
  }
  if (val >= 1e9) {
    const numStr = (val / 1e9).toFixed(2).replace(/\.?0+$/, '').replace('.', ',');
    return { value: `Rp${numStr}`, unit: 'Miliar' };
  }
  const numStr = (val / 1e6).toFixed(1).replace(/\.?0+$/, '').replace('.', ',');
  return { value: `Rp${numStr}`, unit: 'Juta' };
}

function formatShortRupiah(amount) {
  const val = Number(amount || 0);
  if (val >= 1e12) {
    return `Rp${(val / 1e12).toFixed(2).replace(/\.?0+$/, '').replace('.', ',')} T`;
  }
  if (val >= 1e9) {
    return `Rp${(val / 1e9).toFixed(2).replace(/\.?0+$/, '').replace('.', ',')} M`;
  }
  if (val >= 1e6) {
    return `Rp${(val / 1e6).toFixed(1).replace(/\.?0+$/, '').replace('.', ',')} Jt`;
  }
  if (val >= 1e3) {
    return `Rp${(val / 1e3).toFixed(1).replace(/\.?0+$/, '').replace('.', ',')} Rb`;
  }
  return `Rp${Math.round(val)}`;
}

function parseBudgetToTrillion(budgetText) {
  if (!budgetText || typeof budgetText !== 'string') return 0;
  const cleaned = budgetText.replace(/Rp/gi, '').trim().replace(',', '.');
  const match = cleaned.match(/([\d.]+)\s*([TM]|Jt)?/i);
  if (!match) return 0;
  const num = Number.parseFloat(match[1]);
  if (!Number.isFinite(num)) return 0;
  const unit = (match[2] || '').toUpperCase();
  if (unit === 'T') return num;
  if (unit === 'M') return num / 1000;
  if (unit === 'JT') return num / 1_000_000;
  return num;
}

function escapeCsvCell(value) {
  let str = String(value ?? '').replace(/\r?\n/g, ' ');
  // Mencegah CSV Formula Injection di spreadsheet
  if (/^[=+\-@\t\r]/.test(str)) {
    str = `'${str}`;
  }
  return `"${str.replace(/"/g, '""')}"`;
}

function buildProjectFilter(query) {
  const region = VALID_REGION_RE.test(query.region || '') ? String(query.region).toLowerCase() : 'jakarta';
  const sectorRaw = typeof query.sector === 'string' ? query.sector.trim().toLowerCase() : '';
  const sector = sectorRaw && sectorRaw !== 'all' && VALID_SECTOR_RE.test(sectorRaw) ? sectorRaw : '';
  const statusRaw = typeof query.status === 'string' ? query.status.trim().toLowerCase() : 'all';
  const status = VALID_STATUSES.has(statusRaw) ? statusRaw : 'all';
  const q = sanitizeSearchQuery(query.q);

  const conditions = ['p.region_code = ?'];
  const params = [region];

  if (sector) {
    conditions.push('p.sector_code = ?');
    params.push(sector);
  }
  if (status !== 'all') {
    conditions.push('p.status = ?');
    params.push(status);
  }
  if (q) {
    const like = `%${q}%`;
    conditions.push('(p.title LIKE ? OR p.description LIKE ? OR p.vendor_name LIKE ? OR p.tender_id LIKE ?)');
    params.push(like, like, like, like);
  }

  return {
    region,
    sector,
    status,
    q,
    whereClause: conditions.join(' AND '),
    params,
  };
}

// ----------------------------------------------------------------------------
// GET /api/health
// ----------------------------------------------------------------------------
router.get('/health', async (_req, res) => {
  try {
    await testConnection();
    res.json({ status: 'ok', database: 'connected', timestamp: new Date().toISOString() });
  } catch (err) {
    res.status(503).json({
      status: 'error',
      database: 'disconnected',
      message: err.message,
    });
  }
});

// ----------------------------------------------------------------------------
// GET /api/regions/:regionCode/summary
// ----------------------------------------------------------------------------
router.get('/regions/:regionCode/summary', async (req, res, next) => {
  try {
    const regionCode = String(req.params.regionCode || '').trim().toLowerCase();
    if (!VALID_REGION_RE.test(regionCode)) {
      return res.status(400).json({ error: 'Kode wilayah tidak valid.' });
    }

    const [regionRows] = await pool.query(
      `SELECT id, code, name, fiscal_year, total_text, planned_amount,
              realized_amount, remaining_amount, realization_pct, summary_json, updated_at
       FROM regions WHERE code = ? LIMIT 1`,
      [regionCode]
    );

    if (regionRows.length === 0) {
      return res.status(404).json({ error: `Data wilayah '${regionCode}' tidak ditemukan di database.` });
    }

    const reg = regionRows[0];
    let summaryList = [];
    if (Array.isArray(reg.summary_json)) {
      summaryList = reg.summary_json;
    } else if (typeof reg.summary_json === 'string') {
      try {
        summaryList = JSON.parse(reg.summary_json);
      } catch {
        summaryList = [];
      }
    }

    const plannedPair = formatAmountPair(reg.planned_amount);
    const realizedPair = formatAmountPair(reg.realized_amount);
    const remainingPair = formatAmountPair(reg.remaining_amount);
    const pctComma = Number(reg.realization_pct).toFixed(1).replace('.', ',');

    const metrics = [
      {
        label: 'Plafon Direncanakan (APBD)',
        value: plannedPair.value,
        unit: plannedPair.unit,
        icon: 'account_balance_wallet',
        desc: `Total pagu APBD ${reg.name} disahkan bersama DPRD untuk pembiayaan publik sepanjang tahun anggaran ${reg.fiscal_year}.`,
        foot: `Perda APBD ${reg.name} TA ${reg.fiscal_year}`,
        progress: null,
      },
      {
        label: 'Sudah Terpakai (Realisasi)',
        value: realizedPair.value,
        unit: realizedPair.unit,
        icon: 'payments',
        desc: 'Uang yang sudah dicairkan ke proyek fisik, gaji pelayanan publik, serta pengadaan barang hingga triwulan berjalan.',
        foot: `${pctComma}% Cair • Penyerapan terjadwal`,
        progress: Number(reg.realization_pct),
      },
      {
        label: 'Sisa Dana Kas Tersedia',
        value: remainingPair.value,
        unit: remainingPair.unit,
        icon: 'savings',
        desc: 'Dana yang dialokasikan untuk penyelesaian proyek konstruksi akhir tahun serta cadangan darurat kebencanaan.',
        foot: `Batas serapan 31 Desember ${reg.fiscal_year}`,
        progress: null,
      },
    ];

    const [sectorRows] = await pool.query(
      `SELECT sector_code, emoji, icon, name, full_name, budget_text, plan_text,
              actual_text, pct, status_text, bar_class, focus, tag, featured
       FROM sectors
       WHERE region_code = ?`,
      [regionCode]
    );

    sectorRows.sort((a, b) => {
      const ia = SECTOR_ORDER.indexOf(a.sector_code);
      const ib = SECTOR_ORDER.indexOf(b.sector_code);
      return (ia === -1 ? 999 : ia) - (ib === -1 ? 999 : ib);
    });

    const totalSectorBudgetT = sectorRows.reduce((acc, s) => acc + parseBudgetToTrillion(s.plan_text), 0) || 1;
    const sectors = sectorRows.map((s) => {
      const valT = parseBudgetToTrillion(s.plan_text);
      return {
        id: s.sector_code,
        sectorCode: s.sector_code,
        emoji: s.emoji,
        icon: s.icon,
        name: s.name,
        fullName: s.full_name,
        budget: s.budget_text,
        plan: s.plan_text,
        actual: s.actual_text,
        pct: Number(s.pct),
        sharePct: Number(((valT / totalSectorBudgetT) * 100).toFixed(1)),
        statusText: s.status_text,
        barClass: s.bar_class || '',
        focus: s.focus,
        tag: s.tag,
        featured: Boolean(s.featured),
      };
    });

    // Top 3 Radar Waspada: paket dengan diff_pct tertinggi di wilayah aktif
    const [radarRows] = await pool.query(
      `SELECT p.id, p.tender_id, p.sector_code, p.title, p.description,
              p.contract_amount, p.contract_text, p.benchmark_amount, p.benchmark_text,
              p.diff_pct, p.vendor_name, p.status, p.status_label, p.source_portal,
              pi.item_name AS top_item_name,
              pi.spec_kak AS top_item_spec,
              pi.apbd_price_text AS top_apbd_price,
              pi.inaproc_price_text AS top_inaproc_price
       FROM projects p
       LEFT JOIN project_items pi ON pi.id = (
         SELECT pi2.id FROM project_items pi2
         WHERE pi2.project_id = p.id
         ORDER BY pi2.diff_pct DESC
         LIMIT 1
       )
       WHERE p.region_code = ?
       ORDER BY p.diff_pct DESC
       LIMIT 3`,
      [regionCode]
    );

    const radarWaspada = radarRows.map((r) => {
      const diffPct = Number(r.diff_pct || 0);
      const ratio = r.benchmark_amount > 0 ? Number(r.contract_amount) / Number(r.benchmark_amount) : 1 + diffPct / 100;
      const ratioText = ratio.toFixed(1).replace('.', ',');
      const selisihNominal = Number(r.contract_amount) - Number(r.benchmark_amount);
      let badge = 'Sesuai Pagu/HPS';
      if (diffPct > 30) {
        badge = `${ratioText}x Lebih Mahal`;
      } else if (diffPct > 10) {
        badge = `+${Math.round(diffPct)}% Perlu Cek`;
      } else if (diffPct < -1) {
        badge = `Hemat ${Math.abs(Math.round(diffPct))}% vs Pagu`;
      }
      const diffSign = selisihNominal >= 0 ? '+' : '-';
      return {
        id: r.id,
        projectId: r.id,
        tenderId: r.tender_id,
        sectorId: r.sector_code,
        status: r.status,
        badge,
        title: r.top_item_name || r.title,
        packageTitle: r.title,
        agency: `${r.vendor_name} • ${r.tender_id}`,
        apbdPrice: r.top_apbd_price || r.contract_text,
        lkppPrice: r.top_inaproc_price || r.benchmark_text,
        diff: `${diffSign}${formatShortRupiah(Math.abs(selisihNominal))} (${diffPct >= 0 ? '+' : ''}${Math.round(diffPct)}%)`,
        diffPct,
        desc: r.top_item_spec ? `${r.top_item_spec}. ${r.description}` : r.description,
      };
    });

    const [syncRows] = await pool.query(
      `SELECT executed_at, status FROM scrape_logs
       WHERE region_code = ? OR region_code IS NULL
       ORDER BY executed_at DESC LIMIT 1`,
      [regionCode]
    );

    res.json({
      region: {
        code: reg.code,
        name: reg.name,
        fiscalYear: reg.fiscal_year,
        label: `${reg.name} • TA ${reg.fiscal_year}`,
        totalText: reg.total_text,
        plannedAmount: Number(reg.planned_amount),
        realizedAmount: Number(reg.realized_amount),
        remainingAmount: Number(reg.remaining_amount),
        realizationPct: Number(reg.realization_pct),
        updatedAt: reg.updated_at,
        metrics,
        summary: summaryList,
      },
      sectors,
      radarWaspada,
      lastSync: syncRows[0] || null,
    });
  } catch (err) {
    next(err);
  }
});

// ----------------------------------------------------------------------------
// GET /api/projects
// Query: ?region=...&sector=...&status=...&q=...&page=1&limit=20
// ----------------------------------------------------------------------------
router.get('/projects', async (req, res, next) => {
  try {
    const filter = buildProjectFilter(req.query);
    const page = parsePositiveInt(req.query.page, 1, 1, 10000);
    const limit = parsePositiveInt(req.query.limit, 20, 1, 100);
    const offset = (page - 1) * limit;

    const [countRows] = await pool.query(
      `SELECT COUNT(*) AS total FROM projects p WHERE ${filter.whereClause}`,
      filter.params
    );
    const total = Number(countRows[0]?.total || 0);
    const totalPages = Math.max(1, Math.ceil(total / limit));

    const [rows] = await pool.query(
      `SELECT p.id, p.tender_id, p.region_code, p.sector_code, p.title, p.description,
              p.contract_amount, p.contract_text, p.benchmark_amount, p.benchmark_text,
              p.diff_pct, p.vendor_name, p.status, p.status_label, p.source_portal, p.scraped_at,
              COUNT(pi.id) AS item_count
       FROM projects p
       LEFT JOIN project_items pi ON pi.project_id = p.id
       WHERE ${filter.whereClause}
       GROUP BY p.id
       ORDER BY p.diff_pct DESC, p.id ASC
       LIMIT ? OFFSET ?`,
      [...filter.params, limit, offset]
    );

    const projects = rows.map((p) => ({
      id: p.id,
      tenderId: p.tender_id,
      regionCode: p.region_code,
      sectorId: p.sector_code,
      title: p.title,
      desc: p.description,
      contractAmount: Number(p.contract_amount),
      contractText: p.contract_text,
      benchmarkAmount: Number(p.benchmark_amount),
      benchmarkText: p.benchmark_text,
      diffPct: Number(p.diff_pct),
      vendor: p.vendor_name,
      status: p.status,
      statusLabel: p.status_label,
      sourcePortal: p.source_portal,
      scrapedAt: p.scraped_at,
      itemCount: Number(p.item_count || 0),
    }));

    res.json({
      region: filter.region,
      sector: filter.sector || null,
      status: filter.status,
      q: filter.q,
      page,
      limit,
      total,
      totalPages,
      projects,
    });
  } catch (err) {
    next(err);
  }
});

// ----------------------------------------------------------------------------
// GET /api/projects/:id/items
// Query: ?page=1&limit=50
// ----------------------------------------------------------------------------
router.get('/projects/:id/items', async (req, res, next) => {
  try {
    const projectId = parsePositiveInt(req.params.id, 0, 1, Number.MAX_SAFE_INTEGER);
    if (!projectId) {
      return res.status(400).json({ error: 'ID proyek harus berupa angka bulat positif.' });
    }

    const page = parsePositiveInt(req.query.page, 1, 1, 10000);
    const limit = parsePositiveInt(req.query.limit, 50, 1, 100);

    const [projRows] = await pool.query(
      `SELECT id, tender_id, region_code, sector_code, title, description,
              contract_amount, contract_text, benchmark_amount, benchmark_text,
              diff_pct, vendor_name, status, status_label, source_portal
       FROM projects WHERE id = ? LIMIT 1`,
      [projectId]
    );

    if (projRows.length === 0) {
      return res.status(404).json({ error: `Proyek dengan ID ${projectId} tidak ditemukan.` });
    }

    const proj = projRows[0];
    const [countRows] = await pool.query(
      'SELECT COUNT(*) AS total FROM project_items WHERE project_id = ?',
      [projectId]
    );
    const totalItems = Number(countRows[0]?.total || 0);
    const totalPages = Math.max(1, Math.ceil(totalItems / limit));
    const currentPage = Math.min(page, totalPages);
    const offset = (currentPage - 1) * limit;

    const [itemRows] = await pool.query(
      `SELECT id, item_name, spec_kak, qty, apbd_unit_price, apbd_price_text,
              inaproc_unit_price, inaproc_price_text, diff_pct, status, diff_label
       FROM project_items
       WHERE project_id = ?
       ORDER BY id ASC
       LIMIT ? OFFSET ?`,
      [projectId, limit, offset]
    );

    const items = itemRows.map((it) => ({
      id: it.id,
      name: it.item_name,
      spec: it.spec_kak,
      qty: Number(it.qty),
      apbdUnitPrice: Number(it.apbd_unit_price),
      apbd: it.apbd_price_text,
      inaprocUnitPrice: Number(it.inaproc_unit_price),
      inaproc: it.inaproc_price_text,
      diffPct: Number(it.diff_pct),
      status: it.status,
      diff: it.diff_label,
    }));

    const startIndex = totalItems === 0 ? 0 : offset + 1;
    const endIndex = Math.min(offset + items.length, totalItems);

    res.json({
      project: {
        id: proj.id,
        tenderId: proj.tender_id,
        regionCode: proj.region_code,
        sectorId: proj.sector_code,
        title: proj.title,
        desc: proj.description,
        contractAmount: Number(proj.contract_amount),
        contractText: proj.contract_text,
        benchmarkAmount: Number(proj.benchmark_amount),
        benchmarkText: proj.benchmark_text,
        diffPct: Number(proj.diff_pct),
        vendor: proj.vendor_name,
        status: proj.status,
        statusLabel: proj.status_label,
        sourcePortal: proj.source_portal,
      },
      pagination: {
        page: currentPage,
        limit,
        totalItems,
        totalPages,
        startIndex,
        endIndex,
      },
      items,
    });
  } catch (err) {
    next(err);
  }
});

// ----------------------------------------------------------------------------
// GET /api/export/csv
// Query: ?region=...&sector=...&status=...&q=...
// ----------------------------------------------------------------------------
router.get('/export/csv', async (req, res, next) => {
  try {
    const filter = buildProjectFilter(req.query);

    const [rows] = await pool.query(
      `SELECT p.region_code, p.sector_code, p.tender_id, p.title, p.vendor_name,
              p.contract_text, p.benchmark_text, p.diff_pct, p.status_label, p.source_portal
       FROM projects p
       WHERE ${filter.whereClause}
       ORDER BY p.diff_pct DESC, p.id ASC`,
      filter.params
    );

    const header = [
      'Wilayah',
      'Sektor',
      'Kode Tender/RUP',
      'Paket Proyek',
      'Rekanan / Pemenang',
      'Nilai Kontrak',
      'Acuan Inaproc',
      'Selisih (%)',
      'Status Kewajaran',
      'Sumber Portal',
    ];

    const lines = [
      header.map(escapeCsvCell).join(','),
      ...rows.map((r) =>
        [
          r.region_code,
          r.sector_code,
          r.tender_id,
          r.title,
          r.vendor_name,
          r.contract_text,
          r.benchmark_text,
          `${r.diff_pct}%`,
          r.status_label,
          r.source_portal,
        ]
          .map(escapeCsvCell)
          .join(',')
      ),
    ];

    const csvBody = '\uFEFF' + lines.join('\r\n');
    const filename = `audit-apbd-${filter.region}-2025.csv`;

    res.setHeader('Content-Type', 'text/csv; charset=utf-8');
    res.setHeader('Content-Disposition', `attachment; filename="${filename}"`);
    res.status(200).send(csvBody);
  } catch (err) {
    next(err);
  }
});

module.exports = router;
