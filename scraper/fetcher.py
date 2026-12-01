"""
Orkestrator Pengambilan Data Multi-Sumber (Fetcher) KawalUangKita.

Mengatur:
  - User-Agent riset akademik/transparansi publik (UU KIP No. 14/2008)
  - Rate limiting antar-request agar tidak membebani server pemerintah
  - Retry dengan exponential backoff
  - Hybrid fallback berbasis dataset terbuka resmi saat portal gangguan/dibatasi
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

import requests

logger = logging.getLogger("kawaluangkita.fetcher")


@dataclass
class SourceFetchResult:
    """Hasil pengambilan data dari satu konektor/portal."""

    source_name: str
    region_code: Optional[str]
    mode: str  # 'live' | 'hybrid_fallback'
    records: List[Any] = field(default_factory=list)
    error_message: Optional[str] = None

    @property
    def count(self) -> int:
        return len(self.records)


class HttpFetcher:
    """HTTP client ramah server pemerintah dengan rate limiting & exponential backoff."""

    def __init__(
        self,
        user_agent: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
        rate_limit_seconds: Optional[float] = None,
        max_retries: Optional[int] = None,
        live_probe: Optional[bool] = None,
    ) -> None:
        self.user_agent = user_agent or os.getenv(
            "SCRAPER_USER_AGENT",
            "KawalUangKita-CivicAuditBot/1.0 (+https://kawaluangkita.id; Riset Transparansi Publik UU KIP 14/2008)",
        )
        self.timeout_seconds = float(
            timeout_seconds if timeout_seconds is not None else os.getenv("SCRAPER_TIMEOUT_SECONDS", "10")
        )
        self.rate_limit_seconds = float(
            rate_limit_seconds if rate_limit_seconds is not None else os.getenv("SCRAPER_RATE_LIMIT_SECONDS", "1.2")
        )
        self.max_retries = int(
            max_retries if max_retries is not None else os.getenv("SCRAPER_MAX_RETRIES", "2")
        )
        if live_probe is None:
            self.live_probe = os.getenv("SCRAPER_LIVE_PROBE", "true").lower() in ("1", "true", "yes")
        else:
            self.live_probe = live_probe

        self._last_request_ts: float = 0.0
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": self.user_agent,
                "Accept": "application/json, text/html, application/xhtml+xml;q=0.9, */*;q=0.8",
                "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
            }
        )

    def _respect_rate_limit(self) -> None:
        elapsed = time.monotonic() - self._last_request_ts
        if self._last_request_ts > 0 and elapsed < self.rate_limit_seconds:
            sleep_for = self.rate_limit_seconds - elapsed
            time.sleep(sleep_for)
        self._last_request_ts = time.monotonic()

    def get_with_retry(
        self,
        url: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> requests.Response:
        """Melakukan HTTP GET dengan jeda rate-limit dan exponential backoff."""
        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            self._respect_rate_limit()
            try:
                resp = self.session.get(
                    url,
                    params=params,
                    headers=headers,
                    timeout=self.timeout_seconds,
                )
                if resp.status_code in (429, 500, 502, 503, 504):
                    raise requests.HTTPError(
                        f"HTTP {resp.status_code} dari {url}", response=resp
                    )
                resp.raise_for_status()
                return resp
            except requests.RequestException as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    backoff = 2 ** attempt
                    logger.warning(
                        "Gagal mengakses %s (percobaan %d/%d): %s. Mengulang dalam %ds...",
                        url,
                        attempt + 1,
                        self.max_retries + 1,
                        exc,
                        backoff,
                    )
                    time.sleep(backoff)
        raise RuntimeError(f"Gagal mengakses {url} setelah {self.max_retries + 1} percobaan: {last_exc}")

    def fetch_with_fallback(
        self,
        *,
        source_name: str,
        region_code: Optional[str],
        live_fn: Callable[[], List[Any]],
        fallback_fn: Callable[[], List[Any]],
    ) -> SourceFetchResult:
        """
        Mencoba pengambilan data langsung (live) terlebih dahulu; jika gagal atau
        portal mengalami gangguan/pemeliharaan, otomatis menggunakan dataset terbuka resmi.
        """
        if not self.live_probe:
            records = fallback_fn()
            return SourceFetchResult(
                source_name=source_name,
                region_code=region_code,
                mode="hybrid_fallback",
                records=records,
                error_message="SCRAPER_LIVE_PROBE=false (menggunakan dataset terbuka terkurasi)",
            )

        try:
            live_records = live_fn()
            if live_records:
                logger.info("[%s | %s] Berhasil mengambil %d rekaman live.", source_name, region_code or "all", len(live_records))
                return SourceFetchResult(
                    source_name=source_name,
                    region_code=region_code,
                    mode="live",
                    records=live_records,
                )
            raise ValueError("Respon portal kosong atau struktur HTML/JSON berubah.")
        except Exception as exc:
            logger.warning(
                "[%s | %s] Portal tidak mengembalikan data terstruktur (%s). Mengaktifkan hybrid fallback dataset resmi.",
                source_name,
                region_code or "all",
                exc,
            )
            fallback_records = fallback_fn()
            return SourceFetchResult(
                source_name=source_name,
                region_code=region_code,
                mode="hybrid_fallback",
                records=fallback_records,
                error_message=str(exc)[:500],
            )


class PipelineOrchestrator:
    """Mengorkestrasi pemanggilan APBD, SIRUP, LPSE, dan Inaproc untuk semua wilayah."""

    def __init__(self, fetcher: Optional[HttpFetcher] = None) -> None:
        from .connectors.apbd_connector import APBDConnector
        from .connectors.inaproc_connector import InaprocConnector
        from .connectors.lpse_connector import LPSEConnector
        from .connectors.sirup_connector import SIRUPConnector

        self.fetcher = fetcher or HttpFetcher()
        self.apbd = APBDConnector(self.fetcher)
        self.sirup = SIRUPConnector(self.fetcher)
        self.lpse = LPSEConnector(self.fetcher)
        self.inaproc = InaprocConnector(self.fetcher)

    def collect_all(self, regions: Optional[List[str]] = None) -> Dict[str, Any]:
        """Menjalankan seluruh konektor dan mengembalikan bundle data mentah + log sumber."""
        target_regions = regions or ["jakarta", "bandung", "surabaya"]
        logs: List[SourceFetchResult] = []

        # 1. Harga referensi komoditas Inaproc / E-Katalog LKPP
        inaproc_res = self.inaproc.fetch_reference_catalog()
        logs.append(inaproc_res)

        regions_payload: Dict[str, Dict[str, Any]] = {}
        for region_code in target_regions:
            apbd_res = self.apbd.fetch_region_apbd(region_code)
            sirup_res = self.sirup.fetch_rup_packages(region_code)
            lpse_res = self.lpse.fetch_tender_results(region_code)

            logs.extend([apbd_res, sirup_res, lpse_res])
            regions_payload[region_code] = {
                "apbd": apbd_res.records[0] if apbd_res.records else {},
                "sirup_packages": sirup_res.records,
                "lpse_tenders": lpse_res.records,
            }

        return {
            "inaproc_catalog": inaproc_res.records,
            "regions": regions_payload,
            "source_logs": logs,
        }
