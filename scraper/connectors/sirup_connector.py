"""
Konektor SIRUP LKPP / INAPROC (`https://sirup.inaproc.id`).

Mengambil data real live paket Rencana Umum Pengadaan (Kode RUP, nama paket,
pagu anggaran, metode pemilihan, jenis pengadaan, dan satuan kerja/OPD) untuk
KLPD Provinsi DKI Jakarta (`334`), Kota Bandung (`373`), dan Kota Surabaya (`804`),
lalu memetakannya ke salah satu dari 12 kode sektor.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Any, Dict, List, Optional

from bs4 import BeautifulSoup

from ..fetcher import HttpFetcher, SourceFetchResult

logger = logging.getLogger("kawaluangkita.connectors.sirup")

SIRUP_BASE_URL = "https://sirup.inaproc.id"
INAPROC_GATEWAY_URL = "https://data.inaproc.id/api/v1/rup/paket-penyedia"

SIRUP_KLPD_MAP = {
    "jakarta": {"kldi": "334", "id_klpd": "D69", "nama_klpd": "Provinsi DKI Jakarta"},
    "bandung": {"kldi": "373", "id_klpd": "D99", "nama_klpd": "Kota Bandung"},
    "surabaya": {"kldi": "804", "id_klpd": "D181", "nama_klpd": "Kota Surabaya"},
}

# Pemetaan awalan Kode Rekening Permendagri 90/2019 (MAK) -> 12 Sektor
MAK_SECTOR_PREFIX = {
    "1.01": "pendidikan",
    "1.02": "kesehatan",
    "1.03": "infrastruktur",
    "1.04": "perumahan",
    "1.05": "damkar",
    "1.06": "bansos",
    "2.07": "naker",
    "2.09": "pangan",
    "2.11": "lingkungan",
    "2.12": "dukcapil",
    "2.15": "transportasi",
    "3.26": "pariwisata",
    "3.27": "pangan",
}

SECTOR_KEYWORD_RULES = [
    ("pendidikan", ["pendidikan", "sekolah", "smp", "sdn", "sma", "smk", "kurikulum", "meubelair", "belajar", "guru", "siswa", "paud", "perpustakaan"]),
    ("kesehatan", ["kesehatan", "puskesmas", "rsud", "obat", "usg", "stunting", "ambulans", "alkes", "medis", "farmasi", "rumah sakit", "posyandu", "klinik"]),
    ("infrastruktur", ["bina marga", "pekerjaan umum", "cipta karya", "pupr", "jalan", "aspal", "hotmix", "trotoar", "jembatan", "pju", "lampu jalan", "konstruksi", "gedung"]),
    ("bansos", ["sosial", "bansos", "sembako", "lansia", "disabilitas", "panti", "kemiskinan", "pkh", "bantuan sosial"]),
    ("transportasi", ["perhubungan", "dishub", "transportasi", "bus", "halte", "mikrobus", "jaklingko", "feeder", "lalu lintas", "parkir", "rambu", "terminal"]),
    ("lingkungan", ["lingkungan hidup", "dlh", "pertamanan", "taman", "sampah", "pompa air", "banjir", "drainase", "sumber daya air", "sda", "kali", "limbah", "kebersihan"]),
    ("perumahan", ["perumahan", "rusunawa", "rusun", "permukiman", "bedah rumah", "kawasan kumuh"]),
    ("pangan", ["ketahanan pangan", "pertanian", "beras", "minyak goreng", "pasar murah", "pangan", "dkpp", "kelautan", "perikanan", "ternak"]),
    ("damkar", ["pemadam", "damkar", "trantibum", "satpol pp", "kebakaran", "bencana", "bpbd", "penyelamatan", "hydrant"]),
    ("naker", ["tenaga kerja", "disnaker", "blk", "pelatihan kerja", "vokasi", "ketenagakerjaan", "transmigrasi"]),
    ("dukcapil", ["dukcapil", "disdukcapil", "kependudukan", "kominfo", "kelurahan", "adminduk", "ktp", "akta", "server", "laptop", "komputer", "ti ", "tik "]),
    ("pariwisata", ["pariwisata", "kebudayaan", "disbudpar", "kesenian", "museum", "teater", "budaya", "cagar", "wisata", "olahraga"]),
]


def map_package_to_sector(package_name: str, satker_opd: str, mak: str = "", hint: str = "") -> str:
    """Memetakan paket pengadaan SIRUP ke salah satu dari 12 kode sektor."""
    if mak:
        prefix = ".".join(mak.strip().split(".")[:2])
        if prefix in MAK_SECTOR_PREFIX:
            return MAK_SECTOR_PREFIX[prefix]

    text = f"{package_name} {satker_opd} {hint}".lower()
    for sector_code, keywords in SECTOR_KEYWORD_RULES:
        if any(kw in text for kw in keywords):
            return sector_code
    return "infrastruktur"


def _parse_volume_qty(volume_text: str) -> int:
    """Mengekstrak angka kuantitas wajar dari teks Volume Pekerjaan SIRUP."""
    if not volume_text:
        return 1
    m = re.search(r"(\d+(?:[.,]\d+)?)", volume_text)
    if not m:
        return 1
    try:
        val = int(float(m.group(1).replace(".", "").replace(",", ".")))
        return max(1, min(val, 100_000))
    except ValueError:
        return 1


class SIRUPConnector:
    """Konektor Rencana Umum Pengadaan live dari SIRUP INAPROC LKPP."""

    def __init__(self, fetcher: HttpFetcher) -> None:
        self.fetcher = fetcher

    def _fetch_package_detail(self, id_paket: str) -> Dict[str, str]:
        """Mengambil rincian spesifikasi, volume pekerjaan, uraian, dan MAK dari halaman detail SIRUP."""
        url = f"{SIRUP_BASE_URL}/sirup/rup/detailPaketPenyedia2020"
        resp = self.fetcher.get_with_retry(url, params={"idPaket": str(id_paket)})
        soup = BeautifulSoup(resp.text, "html.parser")
        info: Dict[str, str] = {}

        for tr in soup.select("tr"):
            cells = [re.sub(r"\s+", " ", td.get_text(" ", strip=True)) for td in tr.find_all(["th", "td"])]
            if len(cells) >= 2:
                key = cells[0].strip()
                val = cells[1].strip()
                if key in ("Volume Pekerjaan", "Uraian Pekerjaan", "Spesifikasi Pekerjaan", "Lokasi Pekerjaan", "Sumber Dana"):
                    info[key] = val

        # Cari kode MAK (contoh: 1.02.01.2.10.0001)
        mak_match = re.search(r"\b(\d\.\d{2}\.\d{2}\.\d\.\d{2}\.\d{4})\b", info.get("Sumber Dana", ""))
        if mak_match:
            info["MAK"] = mak_match.group(1)
        return info

    def _fetch_live_sirup(self, region_code: str) -> List[Dict[str, Any]]:
        """
        Mengambil paket RUP TA 2025 secara langsung dari SIRUP INAPROC
        (atau Data INAPROC API Gateway bila `INAPROC_API_TOKEN` disetel).
        """
        klpd = SIRUP_KLPD_MAP[region_code]
        api_token = os.getenv("INAPROC_API_TOKEN", "").strip()

        # Jalur 1: API Gateway resmi jika user memiliki JWT token
        if api_token:
            resp = self.fetcher.get_with_retry(
                INAPROC_GATEWAY_URL,
                params={"kd_klpd": klpd["id_klpd"], "tahun_anggaran": 2025, "status": "Terumumkan"},
                headers={"Authorization": f"Bearer {api_token}"},
            )
            payload = resp.json()
            rows = payload.get("data") or []
            if rows:
                out = []
                for row in rows[:60]:
                    pkg_name = str(row.get("nama_paket") or "")
                    satker = str(row.get("nama_satker") or "")
                    pagu = float(row.get("pagu") or 0)
                    out.append(
                        {
                            "rup_code": str(row.get("kd_rup")),
                            "region_code": region_code,
                            "package_name": pkg_name,
                            "pagu_amount": pagu,
                            "procurement_method": str(row.get("metode_pengadaan") or "Tender"),
                            "jenis_pengadaan": str(row.get("jenis_pengadaan") or "Barang"),
                            "satker_opd": satker,
                            "lokasi": str(row.get("lokasi") or klpd["nama_klpd"]),
                            "volume_text": "1 paket",
                            "qty": 1,
                            "spec_kak": pkg_name,
                            "sector_code": map_package_to_sector(pkg_name, satker),
                            "klpd_name": klpd["nama_klpd"],
                            "source_portal": "data.inaproc.id/api/v1",
                        }
                    )
                return out

        # Jalur 2: Endpoint publik resmi pencarian paket SIRUP INAPROC
        search_url = f"{SIRUP_BASE_URL}/sirup/caripaketctr/search"
        base_params = {
            "tahunAnggaran": "2025",
            "jenisPengadaan": "",
            "metodePengadaan": "",
            "minPagu": "",
            "maxPagu": "",
            "bulan": "",
            "lokasi": "",
            "kldi": klpd["kldi"],
            "pdn": "",
            "ukm": "",
            "draw": "1",
            "columns[0][data]": "",
            "columns[1][data]": "paket",
            "columns[2][data]": "pagu",
            "columns[3][data]": "jenisPengadaan",
            "columns[4][data]": "isPDN",
            "columns[5][data]": "isUMK",
            "columns[6][data]": "metode",
            "columns[7][data]": "pemilihan",
            "order[0][column]": "2",
            "order[0][dir]": "desc",
            "start": "0",
            "length": "250",
            "search[value]": "",
            "search[regex]": "false",
        }
        headers = {
            "X-Requested-With": "XMLHttpRequest",
            "Referer": f"{SIRUP_BASE_URL}/sirup/caripaketctr/index",
        }
        resp = self.fetcher.get_with_retry(search_url, params=base_params, headers=headers)
        payload = resp.json()
        raw_rows = payload.get("data") or []
        if not raw_rows:
            raise ValueError(f"SIRUP INAPROC mengembalikan 0 paket untuk kldi={klpd['kldi']}.")

        # Pilih paket yang beragam di semua 12 sektor (maks 4 paket per sektor agar seimbang)
        by_sector: Dict[str, List[Dict[str, Any]]] = {}
        for row in raw_rows:
            pagu = float(row.get("pagu") or 0)
            if pagu <= 0:
                continue
            pkg_name = str(row.get("paket") or "").strip()
            satker = str(row.get("satuanKerja") or klpd["nama_klpd"]).strip()
            sector = map_package_to_sector(pkg_name, satker)
            bucket = by_sector.setdefault(sector, [])
            if len(bucket) < 4:
                bucket.append(
                    {
                        "rup_code": str(row.get("id")),
                        "region_code": region_code,
                        "package_name": pkg_name,
                        "pagu_amount": pagu,
                        "procurement_method": str(row.get("metode") or "E-Purchasing"),
                        "jenis_pengadaan": str(row.get("jenisPengadaan") or "Barang"),
                        "satker_opd": satker,
                        "lokasi": str(row.get("lokasi") or klpd["nama_klpd"]),
                        "pemilihan": str(row.get("pemilihan") or "2025"),
                        "sumber_dana": str(row.get("sumberDana") or "APBD"),
                        "volume_text": "1 paket",
                        "qty": 1,
                        "spec_kak": f"{row.get('jenisPengadaan') or 'Pengadaan'} • {satker}",
                        "sector_code": sector,
                        "klpd_name": klpd["nama_klpd"],
                        "source_portal": "sirup.inaproc.id",
                    }
                )

        # Perkaya 1 paket teratas per sektor dari detail HTML resmi SIRUP (Volume, Spek, MAK)
        selected: List[Dict[str, Any]] = []
        for sector, items in by_sector.items():
            for idx, item in enumerate(items):
                if idx == 0:
                    try:
                        det = self._fetch_package_detail(item["rup_code"])
                        vol = det.get("Volume Pekerjaan", "")
                        spec = det.get("Spesifikasi Pekerjaan", "") or det.get("Uraian Pekerjaan", "")
                        mak = det.get("MAK", "")
                        if vol:
                            item["volume_text"] = vol
                            item["qty"] = _parse_volume_qty(vol)
                        if spec:
                            item["spec_kak"] = spec
                        if mak:
                            item["mak"] = mak
                            item["sector_code"] = map_package_to_sector(
                                item["package_name"], item["satker_opd"], mak=mak
                            )
                    except Exception as exc:
                        logger.debug("Detail SIRUP %s dilewati: %s", item["rup_code"], exc)
                selected.append(item)

        return selected

    def _fallback_sirup(self, region_code: str) -> List[Dict[str, Any]]:
        """Dataset cadangan bila SIRUP INAPROC sedang pemeliharaan."""
        klpd = SIRUP_KLPD_MAP[region_code]
        return [
            {
                "rup_code": f"RUP-{region_code.upper()}-FALLBACK-1",
                "region_code": region_code,
                "package_name": f"Paket Pengadaan Cadangan {klpd['nama_klpd']}",
                "pagu_amount": 500_000_000.0,
                "procurement_method": "E-Purchasing",
                "jenis_pengadaan": "Barang",
                "satker_opd": klpd["nama_klpd"],
                "lokasi": klpd["nama_klpd"],
                "volume_text": "1 paket",
                "qty": 1,
                "spec_kak": "Mode fallback karena SIRUP sedang tidak terjangkau",
                "sector_code": "infrastruktur",
                "klpd_name": klpd["nama_klpd"],
                "source_portal": "sirup.inaproc.id (fallback)",
            }
        ]

    def fetch_rup_packages(self, region_code: str) -> SourceFetchResult:
        """Mengambil daftar paket RUP live dari SIRUP INAPROC untuk wilayah tertentu."""
        return self.fetcher.fetch_with_fallback(
            source_name="sirup_lkpp",
            region_code=region_code,
            live_fn=lambda: self._fetch_live_sirup(region_code),
            fallback_fn=lambda: self._fallback_sirup(region_code),
        )
