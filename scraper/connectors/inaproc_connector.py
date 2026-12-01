"""
Konektor Inaproc / Katalog Elektronik LKPP (`https://katalog.inaproc.id`).

Memeriksa ketersediaan portal Katalog Elektronik INAPROC v6 serta menyediakan
katalog harga komoditas acuan pasar untuk pencocokan item barang standar
(seperti laptop, proyektor, lampu LED, obat, beras, minyak goreng, dll.).
"""

from __future__ import annotations

import logging
import os
import re
from typing import Any, Dict, List, Optional

from ..fetcher import HttpFetcher, SourceFetchResult

logger = logging.getLogger("kawaluangkita.connectors.inaproc")

KATALOG_BASE_URL = "https://katalog.inaproc.id"
INAPROC_API_KATALOG_URL = "https://data.inaproc.id/api/v1/katalog/produk"


def _tokenize(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{2,}", (text or "").lower()))


def match_reference_price(
    item_name: str,
    spec_kak: str,
    catalog: List[Dict[str, Any]],
    fallback_price: Optional[float] = None,
    min_score: float = 0.48,
) -> Dict[str, Any]:
    """
    Mencocokkan item pengadaan APBD dengan komoditas referensi E-Katalog/Inaproc.
    Hanya mengembalikan harga pembanding bila kemiripan cukup kuat (`>= min_score`)
    agar paket konstruksi/jasa unik tidak dibandingkan secara keliru.
    """
    target_tokens = _tokenize(f"{item_name} {spec_kak}")
    best_match: Optional[Dict[str, Any]] = None
    best_score = 0.0

    for entry in catalog:
        entry_tokens = _tokenize(
            f"{entry['commodity_name']} {entry.get('spec_ref', '')} {' '.join(entry.get('keywords', []))}"
        )
        if not entry_tokens or not target_tokens:
            continue
        intersection = len(target_tokens & entry_tokens)
        union = len(target_tokens | entry_tokens)
        jaccard = intersection / union if union else 0.0
        name_tokens = _tokenize(item_name)
        name_overlap = len(name_tokens & entry_tokens) / max(1, len(name_tokens))
        score = 0.40 * jaccard + 0.60 * name_overlap
        if score > best_score:
            best_score = score
            best_match = entry

    if best_match and best_score >= min_score:
        return {
            "inaproc_unit_price": float(best_match["median_price"]),
            "matched_commodity": best_match["commodity_name"],
            "similarity_score": round(best_score, 3),
            "matched": True,
        }

    return {
        "inaproc_unit_price": float(fallback_price or 0),
        "matched_commodity": item_name,
        "similarity_score": round(best_score, 3),
        "matched": False,
    }


class InaprocConnector:
    """Konektor referensi harga komoditas Katalog Elektronik INAPROC LKPP."""

    def __init__(self, fetcher: HttpFetcher) -> None:
        self.fetcher = fetcher

    def _probe_live_inaproc(self) -> List[Dict[str, Any]]:
        """
        Memeriksa API Gateway resmi bila `INAPROC_API_TOKEN` disetel; jika tidak,
        memverifikasi portal `katalog.inaproc.id` dan menjelaskan perlunya token untuk produk massal.
        """
        api_token = os.getenv("INAPROC_API_TOKEN", "").strip()
        if api_token:
            resp = self.fetcher.get_with_retry(
                INAPROC_API_KATALOG_URL,
                params={"limit": 50},
                headers={"Authorization": f"Bearer {api_token}"},
            )
            payload = resp.json()
            rows = payload.get("data") or []
            if rows:
                return [
                    {
                        "commodity_name": str(r.get("nama_produk") or "Komoditas Inaproc"),
                        "spec_ref": str(r.get("spesifikasi") or ""),
                        "median_price": float(r.get("harga") or 0),
                        "keywords": _tokenize(str(r.get("nama_produk") or "")),
                    }
                    for r in rows
                    if float(r.get("harga") or 0) > 0
                ]

        resp = self.fetcher.get_with_retry(KATALOG_BASE_URL)
        raise ValueError(
            f"Portal katalog.inaproc.id merespons HTTP {resp.status_code} (CSR Next.js SPA); "
            "daftar harga komoditas massal memerlukan INAPROC_API_TOKEN, memakai katalog acuan terkurasi."
        )

    def _fallback_inaproc_catalog(self) -> List[Dict[str, Any]]:
        """Katalog harga median referensi komoditas standar E-Katalog LKPP / Inaproc."""
        items = [
            ("Laptop Kerja Core i5", "RAM 16GB SSD 512GB 14 FHD", 11_800_000, ["laptop", "notebook", "core", "i5", "ssd"]),
            ("Chromebook Pendidikan 4GB/64GB", "ChromeOS 11.6 inci", 4_900_000, ["chromebook", "pendidikan", "siswa"]),
            ("PC All-in-One Kantor", "Core i5 Touchscreen 24", 13_500_000, ["komputer", "pc", "desktop", "all-in-one"]),
            ("Printer Laserjet / Inkjet Kantor", "Duplex Network", 6_500_000, ["printer", "laserjet", "scanner"]),
            ("Proyektor LCD 3500 Lumen", "Native 1080p HDMI", 8_000_000, ["proyektor", "lcd", "infocus"]),
            ("Interactive Smart Board 75", "4K UHD Android", 82_000_000, ["smart", "board", "interactive", "panel"]),
            ("Lampu Jalan LED PJU 90W", "Tiang + Armature LED", 4_100_000, ["lampu", "pju", "led", "penerangan", "jalan"]),
            ("Beras Medium Kemasan 5kg", "SNI kadar air maks 14%", 63_500, ["beras", "sembako", "pangan"]),
            ("Minyak Goreng Kemasan 2 Liter", "Minyak kelapa sawit", 35_000, ["minyak", "goreng", "sembako"]),
            ("Kertas HVS 80gr & Toner", "ATK Kertas Rim", 160_000, ["kertas", "hvs", "toner", "atk"]),
        ]
        return [
            {
                "commodity_name": name,
                "spec_ref": spec,
                "median_price": float(price),
                "keywords": kw,
            }
            for name, spec, price, kw in items
        ]

    def fetch_reference_catalog(self) -> SourceFetchResult:
        """Mengambil katalog harga acuan dari Katalog Elektronik INAPROC."""
        return self.fetcher.fetch_with_fallback(
            source_name="inaproc_ekatalog",
            region_code=None,
            live_fn=self._probe_live_inaproc,
            fallback_fn=self._fallback_inaproc_catalog,
        )
