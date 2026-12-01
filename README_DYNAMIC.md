# KawalUangKita — Panduan Setup Arsitektur Dinamis (MySQL + Scraper + REST API)

Portal civic-tech **KawalUangKita** kini menggunakan arsitektur dinamis berbasis database **MySQL**, pipeline **scraping otomatis multi-sumber**, **REST API** (`Node.js + Express`), serta penyaringan kepatuhan regulasi **UU KIP (UU No. 14/2008)** dan **UU PDP (UU No. 27/2022)**.

---

## Struktur Direktori Baru

```text
dynamic-website_kewarganegaraan/
├── database/
│   └── schema.sql                  # Skema tabel MySQL (regions, sectors, projects, project_items, scrape_logs)
├── scraper/
│   ├── requirements.txt            # Dependensi Python scraper & APScheduler
│   ├── .env.example                # Contoh konfigurasi DB & rate limiting scraper
│   ├── connectors/
│   │   ├── apbd_connector.py       # DJPK Kemenkeu SIKD (csv_apbd real live XML)
│   │   ├── sirup_connector.py      # SIRUP INAPROC (sirup.inaproc.id live paket RUP -> 12 Sektor)
│   │   ├── lpse_connector.py       # SPSE INAPROC (spse.inaproc.id/jakarta|bandung|surabaya live JSON)
│   │   └── inaproc_connector.py    # Katalog INAPROC (katalog.inaproc.id + acuan komoditas / API token)
│   ├── fetcher.py                  # Orkestrator HTTP + rate limit + retry + hybrid fallback
│   ├── privacy_filter.py           # Penyaring PII UU PDP (NIK, NPWP pribadi, HP, alamat, rekening)
│   ├── analyzer.py                 # Mesin komparasi harga (wajar / dicek / flag)
│   ├── db_loader.py                # Upsert transaksional MySQL & pencatatan scrape_logs
│   └── run_pipeline.py             # CLI (--once, --dry-run) & daemon APScheduler (01:00 WIB)
├── backend/
│   ├── package.json                # Dependensi Express, mysql2, cors, helmet, dotenv
│   ├── .env.example                # Contoh konfigurasi PORT & kredensial MySQL API
│   └── src/
│       ├── db.js                   # Pool koneksi MySQL (parameterized queries)
│       ├── routes/api.js           # Endpoint /api/regions/:code/summary, /api/projects, /items, /export/csv
│       └── server.js               # Server Express + CORS + Helmet + static frontend
├── index.html                      # Halaman Beranda
├── jelajah.html                    # Halaman Jelajah Belanja
├── styles.css                      # Design System (Tema Navy & Publik Bersih)
└── app.js                          # Frontend dinamis terintegrasi REST API via fetch()
```

---

## 1. Membuat Database MySQL (`database/schema.sql`)

Pastikan layanan **MySQL / MariaDB** sudah berjalan (misalnya melalui XAMPP Control Panel atau layanan MySQL lokal), lalu impor skema database:

```bash
mysql -u root -p < database/schema.sql
```

Atau di PowerShell Windows (jika memakai XAMPP):

```powershell
Get-Content database\schema.sql -Raw | C:\xampp\mysql\bin\mysql.exe -u root
```

Perintah tersebut akan membuat database `kawal_uang_kita` beserta 5 tabel berelasi: `regions`, `sectors`, `projects`, `project_items`, dan `scrape_logs`.

---

## 2. Mengisi Data Awal dengan Pipeline Scraper (`scraper/`)

### a. Instalasi Dependensi Python

```bash
cd scraper
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux/macOS:
# source .venv/bin/activate

pip install -r requirements.txt
```

### b. Konfigurasi `.env` Scraper

Salin `scraper/.env.example` menjadi `scraper/.env` dan sesuaikan kredensial MySQL Anda (serta opsional `INAPROC_API_TOKEN` dari `data.inaproc.id/portal` bila ingin mengambil katalog produk massal via API Gateway resmi):

```powershell
Copy-Item scraper\.env.example scraper\.env
```

### c. Eksekusi Manual Pengisian Data Awal (`--once`)

Jalankan dari **root folder proyek**:

```bash
python -m scraper.run_pipeline --once
```

*(Opsional: tambahkan `--no-live` jika lingkungan lokal tidak memiliki akses internet ke portal pemerintah agar langsung memakai dataset terbuka terkurasi, atau `--dry-run` untuk menguji tanpa menulis ke MySQL.)*

Pipeline akan:
1. Mengambil data APBD, RUP SIRUP, hasil lelang LPSE, dan acuan harga E-Katalog Inaproc.
2. Melakukan *cross-matching* Kode RUP dan pencocokan komoditas pasar.
3. Menyensor pola data pribadi individu (NIK, NPWP pribadi, nomor HP, alamat rumah, rekening pribadi) sesuai **UU PDP No. 27/2022**, sambil mempertahankan nama badan usaha (`PT`/`CV`/`Perumda`) dan instansi publik sesuai **UU KIP No. 14/2008**.
4. Mengklasifikasikan indikator kewajaran harga (`wajar` ≤ 10%, `dicek` > 10%–30%, `flag` > 30%).
5. Melakukan *upsert* ke MySQL dan mencatat status tiap sumber di tabel `scrape_logs`.

---

## 3. Menyalakan Server REST API (`backend/`)

### a. Instalasi Dependensi Node.js

```bash
cd backend
npm install
```

### b. Konfigurasi `.env` Backend

```powershell
Copy-Item .env.example .env
```

Pastikan nilai `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, dan `DB_NAME=kawal_uang_kita` sama dengan konfigurasi database Anda.

### c. Menjalankan Server API

```bash
npm start
```

Server akan berjalan pada `http://localhost:3001` dengan endpoint:
- `GET /api/health` — Cek status koneksi MySQL.
- `GET /api/regions/:regionCode/summary` — Ringkasan APBD wilayah (`jakarta`, `bandung`, `surabaya`), 12 sektor, dan Top 3 *Radar Waspada*.
- `GET /api/projects?region=jakarta&sector=pendidikan&status=all&q=&page=1&limit=20` — Daftar paket proyek terfilter & terpaginasi.
- `GET /api/projects/:id/items?page=1&limit=50` — Rincian item satuan proyek dengan paginasi sisi server (50 item/halaman).
- `GET /api/export/csv?region=jakarta` — Unduhan CSV dinamis sesuai filter aktif.

---

## 4. Membuka Frontend Dinamis

Setelah backend berjalan, buka salah satu alamat berikut di browser:
- Langsung melalui server backend: `http://localhost:3001/index.html` dan `http://localhost:3001/jelajah.html`
- Atau melalui Live Server / static server terpisah (frontend otomatis mengarah ke `http://localhost:3001`).

> **Tips Uji Paginasi 50 Item/Halaman:** Buka `jelajah.html`, pilih wilayah **DKI Jakarta**, klik sektor **Kependudukan** (`🆔`), lalu klik tombol **Rincian** pada paket *Pengadaan Perangkat TI Pelayanan Loket Kelurahan & Kios Mandiri (68 Item)* untuk menguji perpindahan halaman `1–50` dan `51–68` langsung dari MySQL.

---

## 5. Menjalankan Penjadwal Scraping Otomatis (01:00 WIB)

Untuk menjalankan pembaruan data harian otomatis setiap pukul **01:00 WIB** menggunakan `APScheduler`, jalankan dari root folder proyek:

```bash
python -m scraper.run_pipeline
```

Biarkan proses berjalan di latar belakang (atau daftarkan sebagai service / Task Scheduler) agar basis data terus diperbarui secara berkala.
