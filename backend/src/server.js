const path = require('path');
const dotenv = require('dotenv');

// Muat .env dari folder backend terlebih dahulu, lalu root proyek
dotenv.config({ path: path.resolve(__dirname, '../.env') });
dotenv.config({ path: path.resolve(__dirname, '../../.env') });

const cors = require('cors');
const express = require('express');
const helmet = require('helmet');
const apiRouter = require('./routes/api');

const app = express();
const PORT = Number(process.env.PORT || 3001);
const PROJECT_ROOT = path.resolve(__dirname, '../..');

// Header keamanan dasar (mengizinkan aset font Google & gaya bawaan pada file statis)
app.use(
  helmet({
    contentSecurityPolicy: false,
    crossOriginResourcePolicy: { policy: 'cross-origin' },
  })
);

// Konfigurasi CORS (mendukung akses lokal dari Live Server / file:// / domain produksi)
const corsOriginsRaw = process.env.CORS_ORIGINS || '*';
const allowedOrigins = corsOriginsRaw
  .split(',')
  .map((s) => s.trim())
  .filter(Boolean);

app.use(
  cors({
    origin: (origin, callback) => {
      if (!origin || allowedOrigins.includes('*') || allowedOrigins.includes(origin)) {
        return callback(null, true);
      }
      return callback(new Error('Origin tidak diizinkan oleh kebijakan CORS.'));
    },
    methods: ['GET', 'OPTIONS'],
  })
);

app.use(express.json({ limit: '100kb' }));

// Endpoint REST API KawalUangKita
app.use('/api', apiRouter);

// Sajikan file frontend statis secara aman (hanya aset publik, bukan backend/scraper/database)
const PUBLIC_FILES = new Set(['/', '/index.html', '/jelajah.html', '/app.js', '/styles.css']);
app.get(Array.from(PUBLIC_FILES), (req, res) => {
  const relPath = req.path === '/' ? 'index.html' : req.path.slice(1);
  res.sendFile(path.join(PROJECT_ROOT, relPath));
});

// Handler 404 API
app.use('/api', (_req, res) => {
  res.status(404).json({ error: 'Endpoint API tidak ditemukan.' });
});

// Global Error Handler
app.use((err, _req, res, _next) => {
  console.error('[API Error]', err);
  const status = err.statusCode || 500;
  res.status(status).json({
    error: status >= 500 ? 'Terjadi kesalahan internal pada server API.' : err.message,
  });
});

if (require.main === module) {
  app.listen(PORT, () => {
    console.log(`KawalUangKita API berjalan di http://localhost:${PORT}`);
    console.log(`Buka frontend melalui http://localhost:${PORT}/index.html atau server statis terpisah.`);
  });
}

module.exports = app;
