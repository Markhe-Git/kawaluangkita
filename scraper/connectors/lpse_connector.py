"""
Konektor SPSE / LPSE INAPROC Daerah:
  - DKI Jakarta: https://spse.inaproc.id/jakarta
  - Kota Bandung: https://spse.inaproc.id/bandung
  - Kota Surabaya: https://spse.inaproc.id/surabaya

Mengambil data lelang/tender real live melalui endpoint DataTables JSON
(`POST /dt/lelang?tahun=2025`) lengkap dengan Kode Tender, Nama Paket,
Instansi/Satker, Tahap, Pagu Anggaran, Nilai HPS/Kontrak, dan Metode Tender.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List

from ..analyzer import format_idr_short
from ..fetcher import HttpFetcher, SourceFetchResult
from .sirup_connector import map_package_to_sector

logger = logging.getLogger("kawaluangkita.connectors.lpse")

LPSE_PORTALS = {
    "jakarta": "https://spse.inaproc.id/jakarta",
    "bandung": "https://spse.inaproc.id/bandung",
    "surabaya": "https://spse.inaproc.id/surabaya",
}


def parse_spse_currency(raw: Any) -> float:
    """Mengubah string rupiah SPSE ('Rp. 620.772.529.712,03' atau '660,9 M') menjadi float."""
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)):
        return float(raw)

    text = str(raw).strip()
    if not text or text.lower() in ("none", "null", "-", "n/a"):
        return 0.0

    # Format ringkas: '660,9 M', '591,9 Jt', '1,4 T', '450 Rb'
    short_match = re.match(r"^(?:Rp\.?\s*)?([\d\.]+(?:,\d+)?)\s*(T|M|Jt|Rb)\b", text, re.IGNORECASE)
    if short_match:
        num = float(short_match.group(1).replace(".", "").replace(",", "."))
        unit = short_match.group(2).lower()
        mult = {"t": 1e12, "m": 1e9, "jt": 1e6, "rb": 1e3}.get(unit, 1.0)
        return round(num * mult, 2)

    # Format penuh: 'Rp. 620.772.529.712,03'
    cleaned = re.sub(r"[^0-9,\.]", "", text)
    if "," in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    else:
        cleaned = cleaned.replace(".", "")
    try:
        return float(cleaned)
    except ValueError:
        return 0.0


class LPSEConnector:
    """Konektor hasil lelang/tender live dari SPSE INAPROC Jakarta, Bandung, Surabaya."""

    def __init__(self, fetcher: HttpFetcher) -> None:
        self.fetcher = fetcher

    def _fetch_live_lpse(self, region_code: str) -> List[Dict[str, Any]]:
        """Mengambil data tender live via sesi SPSE + POST /dt/lelang?tahun=2025."""
        base_url = LPSE_PORTALS[region_code]
        lelang_page_url = f"{base_url}/lelang"

        # Langkah 1: Ambil cookie SPSE_SESSION dan authenticityToken
        page_resp = self.fetcher.get_with_retry(lelang_page_url)
        token_match = re.search(
            r'authenticityToken["\']?\s*[:=]\s*["\']([^"\']+)["\']',
            page_resp.text,
        )
        token = token_match.group(1) if token_match else ""

        # Langkah 2: POST DataTables JSON untuk daftar paket lelang
        dt_url = f"{base_url}/dt/lelang"
        payload = {
            "draw": "1",
            "columns[0][data]": "0",
            "columns[0][searchable]": "true",
            "columns[0][orderable]": "true",
            "start": "0",
            "length": "40",
            "search[value]": "",
            "search[regex]": "false",
        }
        if token:
            payload["authenticityToken"] = token

        self.fetcher._respect_rate_limit()
        dt_resp = self.fetcher.session.post(
            dt_url,
            params={"tahun": "2025"},
            data=payload,
            headers={
                "X-Requested-With": "XMLHttpRequest",
                "Referer": lelang_page_url,
                "Accept": "application/json, text/javascript, */*; q=0.01",
            },
            timeout=self.fetcher.timeout_seconds,
        )
        dt_resp.raise_for_status()
        dt_json = dt_resp.json()
        raw_rows = dt_json.get("data") or []
        if not raw_rows:
            raise ValueError(f"Endpoint {dt_url} mengembalikan 0 data tender.")

        portal_domain = base_url.replace("https://", "")
        tenders: List[Dict[str, Any]] = []
        for row in raw_rows:
            if not isinstance(row, list) or len(row) < 9:
                continue

            kode_tender = str(row[0] or "").strip()
            nama_paket = str(row[1] or "").strip()
            instansi = str(row[2] or "").strip()
            tahap = str(row[3] or "Proses Tender").strip()
            pagu_str = str(row[4] or "").strip()
            metode_eval = str(row[7] or "").strip()
            kategori_ta = str(row[8] or "").strip()
            hps_raw = row[10] if len(row) > 10 else None

            pagu_amount = parse_spse_currency(pagu_str)
            hps_amount = parse_spse_currency(hps_raw)
            contract_amount = hps_amount if hps_amount > 0 else pagu_amount
            if contract_amount <= 0:
                continue

            benchmark_amount = pagu_amount if pagu_amount > 0 else contract_amount
            sector_code = map_package_to_sector(nama_paket, instansi)

            # Catatan transparansi: subhalaman pemenang SPSE dilindungi WAF (HTTP 403),
            # sehingga menampilkan Instansi/Tahap/Metode resmi tanpa merekayasa nama PT palsu.
            vendor_display = f"{instansi} ({tahap})"
            description = f"{kategori_ta} • Metode: {metode_eval or 'Tender'} • Tahap: {tahap}"

            tenders.append(
                {
                    "tender_id": f"SPSE-{region_code.upper()}-{kode_tender}",
                    "spse_kode": kode_tender,
                    "region_code": region_code,
                    "sector_code": sector_code,
                    "title": nama_paket,
                    "description": description,
                    "contract_amount": contract_amount,
                    "contract_text": format_idr_short(contract_amount),
                    "benchmark_amount": benchmark_amount,
                    "benchmark_text": format_idr_short(benchmark_amount),
                    "vendor_name": vendor_display,
                    "custom_status_note": "Sesuai Pagu/HPS SPSE",
                    "source_portal": f"{portal_domain} + sirup.inaproc.id",
                    "items": [
                        {
                            "item_name": nama_paket[:250],
                            "spec_kak": f"{kategori_ta} | {metode_eval} | Pagu Awal: {format_idr_short(benchmark_amount)}",
                            "qty": 1,
                            "apbd_unit_price": contract_amount,
                            "inaproc_unit_price": benchmark_amount,
                        }
                    ],
                }
            )

        return tenders

    def _fallback_lpse(self, region_code: str) -> List[Dict[str, Any]]:
        """Dataset cadangan bila portal SPSE INAPROC tidak merespons."""
        portal_domain = LPSE_PORTALS[region_code].replace("https://", "")
        return [
            {
                "tender_id": f"SPSE-{region_code.upper()}-FALLBACK-1",
                "region_code": region_code,
                "sector_code": "infrastruktur",
                "title": f"Paket Tender Cadangan {region_code.title()}",
                "description": "Portal SPSE sedang tidak dapat diakses; menggunakan fallback sementara.",
                "contract_amount": 500_000_000.0,
                "contract_text": "Rp500 Jt",
                "benchmark_amount": 500_000_000.0,
                "benchmark_text": "Rp500 Jt",
                "vendor_name": f"Pemerintah Daerah {region_code.title()}",
                "custom_status_note": "Data Cadangan",
                "source_portal": f"{portal_domain} (fallback)",
                "items": [
                    {
                        "item_name": f"Paket Cadangan {region_code.title()}",
                        "spec_kak": "Snapshot fallback sementara",
                        "qty": 1,
                        "apbd_unit_price": 500_000_000.0,
                        "inaproc_unit_price": 500_000_000.0,
                    }
                ],
            }
        ]

    def fetch_tender_results(self, region_code: str) -> SourceFetchResult:
        """Mengambil daftar hasil tender live dari SPSE INAPROC."""
        return self.fetcher.fetch_with_fallback(
            source_name=f"lpse_{region_code}",
            region_code=region_code,
            live_fn=lambda: self._fetch_live_lpse(region_code),
            fallback_fn=lambda: self._fallback_lpse(region_code),
        )
