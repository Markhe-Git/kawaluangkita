"""
Skrip Utama & Penjadwal Pipeline Scraping Otomatis KawalUangKita.

Menjalankan:
  1. Pengambilan multi-sumber (DJPK/Satu Data APBD, SIRUP LKPP, LPSE Daerah, Inaproc/E-Katalog)
  2. Cross-matching Kode RUP SIRUP <-> Hasil Tender LPSE <-> Harga Referensi Inaproc
  3. Penyaringan data pribadi sesuai UU PDP (UU No. 27/2022) sambil menjaga
     keterbukaan badan usaha & instansi publik sesuai UU KIP (UU No. 14/2008)
  4. Analisis kewajaran harga (wajar / dicek / flag)
  5. Penyimpanan upsert ke database MySQL + pencatatan `scrape_logs`

Penggunaan:
  python -m scraper.run_pipeline --once          # Eksekusi manual satu kali
  python -m scraper.run_pipeline --once --dry-run # Uji pipeline tanpa menulis ke MySQL
  python -m scraper.run_pipeline                 # Mode daemon harian pukul 01:00 WIB
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

from dotenv import load_dotenv

# Memastikan root proyek ada di sys.path bila dijalankan langsung via `python scraper/run_pipeline.py`
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scraper.analyzer import analyze_project, format_idr_short
from scraper.connectors.inaproc_connector import _tokenize, match_reference_price
from scraper.db_loader import MySQLLoader
from scraper.fetcher import HttpFetcher, PipelineOrchestrator
from scraper.privacy_filter import sanitize_record

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("kawaluangkita.pipeline")


def _load_env() -> None:
    scraper_env = PROJECT_ROOT / "scraper" / ".env"
    root_env = PROJECT_ROOT / ".env"
    if scraper_env.exists():
        load_dotenv(scraper_env)
    elif root_env.exists():
        load_dotenv(root_env)


def _find_matching_sirup(tender_title: str, sirup_packages: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Mencocokkan judul paket SPSE dengan paket RUP SIRUP berdasarkan kemiripan token."""
    t_tokens = _tokenize(tender_title)
    if not t_tokens:
        return {}
    best_pkg: Dict[str, Any] = {}
    best_score = 0.0
    for pkg in sirup_packages:
        p_tokens = _tokenize(pkg.get("package_name", ""))
        if not p_tokens:
            continue
        score = len(t_tokens & p_tokens) / max(1, len(t_tokens | p_tokens))
        if score > best_score:
            best_score = score
            best_pkg = pkg
    return best_pkg if best_score >= 0.45 else {}


def cross_match_and_process(raw_bundle: Dict[str, Any]) -> Tuple[
    List[Dict[str, Any]],
    List[Tuple[Dict[str, Any], List[Dict[str, Any]]]],
    List[Dict[str, Any]],
]:
    """
    Melakukan cross-matching SIRUP <-> LPSE/SPSE <-> Inaproc, penyaringan UU PDP,
    serta analisis selisih kewajaran harga dari data live portal pemerintah.
    """
    inaproc_catalog = raw_bundle.get("inaproc_catalog", [])
    regions_data: List[Dict[str, Any]] = []
    projects_bundle: List[Tuple[Dict[str, Any], List[Dict[str, Any]]]] = []
    upserted_per_region: Dict[str, int] = {}

    for region_code, payload in raw_bundle.get("regions", {}).items():
        apbd_region = sanitize_record(payload.get("apbd", {}))
        if apbd_region:
            regions_data.append(apbd_region)

        sirup_packages = payload.get("sirup_packages", [])
        sirup_by_rup = {pkg["rup_code"]: pkg for pkg in sirup_packages}
        matched_rups = set()
        region_project_count = 0

        # 1. Proses paket tender live dari SPSE INAPROC dan cocokkan dengan SIRUP
        for tender in payload.get("lpse_tenders", []):
            rup_code = tender.get("rup_code")
            sirup_pkg = sirup_by_rup.get(rup_code) if rup_code else _find_matching_sirup(tender.get("title", ""), sirup_packages)
            if sirup_pkg:
                matched_rups.add(sirup_pkg["rup_code"])

            title = (sirup_pkg or {}).get("package_name") or tender.get("title") or f"Paket {tender['tender_id']}"
            sector_code = (sirup_pkg or {}).get("sector_code") or tender.get("sector_code") or "infrastruktur"

            enriched_items = []
            for item in tender.get("items", []):
                qty = max(1, int(item.get("qty") or 1))
                apbd_unit = float(item.get("apbd_unit_price") or 0)
                ref_price = float(item.get("inaproc_unit_price") or 0)
                if ref_price <= 0:
                    if qty > 1:
                        matched = match_reference_price(
                            item.get("item_name", ""),
                            item.get("spec_kak", ""),
                            inaproc_catalog,
                            fallback_price=apbd_unit,
                            min_score=0.55,
                        )
                        ref_price = matched["inaproc_unit_price"]
                    else:
                        ref_price = apbd_unit

                enriched_items.append({**item, "inaproc_unit_price": ref_price})

            raw_project = {
                "tender_id": tender["tender_id"],
                "region_code": region_code,
                "sector_code": sector_code,
                "title": title,
                "description": tender.get("description", ""),
                "contract_amount": tender.get("contract_amount"),
                "contract_text": tender.get("contract_text"),
                "benchmark_amount": tender.get("benchmark_amount"),
                "benchmark_text": tender.get("benchmark_text"),
                "vendor_name": tender.get("vendor_name"),
                "custom_status_note": tender.get("custom_status_note", "Sesuai Pagu/HPS SPSE"),
                "source_portal": tender.get("source_portal", "spse.inaproc.id + sirup.inaproc.id"),
            }

            safe_project = sanitize_record(raw_project)
            safe_items = sanitize_record(enriched_items)
            analyzed_proj, analyzed_items = analyze_project(safe_project, safe_items)
            projects_bundle.append((analyzed_proj, analyzed_items))
            region_project_count += 1

        # 2. Sertakan paket RUP asli dari SIRUP INAPROC agar seluruh 12 sektor terisi data riil
        for pkg in sirup_packages:
            if pkg["rup_code"] in matched_rups:
                continue
            pagu = float(pkg.get("pagu_amount") or 0)
            if pagu <= 0:
                continue

            qty = max(1, int(pkg.get("qty") or 1))
            unit_price = round(pagu / qty, 2)
            # Hanya bandingkan harga satuan komoditas jika volume terpecah jelas (> 1 unit)
            if qty > 1:
                matched = match_reference_price(
                    pkg.get("package_name", ""),
                    pkg.get("spec_kak", ""),
                    inaproc_catalog,
                    fallback_price=unit_price,
                    min_score=0.58,
                )
                ref_unit_price = matched["inaproc_unit_price"]
                bench_amount = round(ref_unit_price * qty, 2)
                note = "Pembanding E-Katalog" if matched.get("matched") else "Sesuai Pagu RUP SIRUP"
            else:
                ref_unit_price = unit_price
                bench_amount = pagu
                note = "Sesuai Pagu RUP SIRUP"

            raw_project = {
                "tender_id": f"SIRUP-{region_code.upper()}-{pkg['rup_code']}",
                "region_code": region_code,
                "sector_code": pkg.get("sector_code", "infrastruktur"),
                "title": pkg["package_name"],
                "description": (
                    f"{pkg.get('satker_opd', '')} • Metode: {pkg.get('procurement_method', 'E-Purchasing')} "
                    f"• Volume: {pkg.get('volume_text', '1 paket')} • Sumber: {pkg.get('sumber_dana', 'APBD')}"
                ),
                "contract_amount": pagu,
                "contract_text": format_idr_short(pagu),
                "benchmark_amount": bench_amount,
                "benchmark_text": format_idr_short(bench_amount),
                "vendor_name": f"{pkg.get('satker_opd', pkg.get('klpd_name', 'OPD'))} (Kode RUP {pkg['rup_code']})",
                "custom_status_note": note,
                "source_portal": pkg.get("source_portal", "sirup.inaproc.id"),
            }
            raw_items = [
                {
                    "item_name": pkg["package_name"][:250],
                    "spec_kak": pkg.get("spec_kak") or f"{pkg.get('jenis_pengadaan', 'Pengadaan')} • {pkg.get('satker_opd', '')}",
                    "qty": qty,
                    "apbd_unit_price": unit_price,
                    "inaproc_unit_price": ref_unit_price,
                }
            ]

            safe_project = sanitize_record(raw_project)
            safe_items = sanitize_record(raw_items)
            analyzed_proj, analyzed_items = analyze_project(safe_project, safe_items)
            projects_bundle.append((analyzed_proj, analyzed_items))
            region_project_count += 1

        upserted_per_region[region_code] = region_project_count

    source_logs = []
    for log_res in raw_bundle.get("source_logs", []):
        reg = log_res.region_code
        if reg and log_res.source_name.startswith("lpse_"):
            upserted = upserted_per_region.get(reg, log_res.count)
        else:
            upserted = log_res.count
        source_logs.append(
            {
                "source_name": log_res.source_name,
                "region_code": reg,
                "records_fetched": log_res.count,
                "records_upserted": upserted,
                "status": log_res.mode,
                "error_message": log_res.error_message,
            }
        )

    return regions_data, projects_bundle, source_logs


def run_once(
    *,
    regions: List[str] | None = None,
    dry_run: bool = False,
    live_probe: bool | None = None,
) -> Dict[str, Any]:
    """Menjalankan satu siklus penuh pipeline scraping & pemuatan MySQL."""
    _load_env()
    logger.info("Memulai eksekusi pipeline KawalUangKita (dry_run=%s)...", dry_run)

    fetcher = HttpFetcher(live_probe=live_probe)
    orchestrator = PipelineOrchestrator(fetcher)
    raw_bundle = orchestrator.collect_all(regions=regions)

    regions_data, projects_bundle, source_logs = cross_match_and_process(raw_bundle)

    total_items = sum(len(items) for _, items in projects_bundle)
    logger.info(
        "Hasil cross-match & analisis UU PDP/KIP: %d wilayah, %d paket proyek, %d item rincian.",
        len(regions_data),
        len(projects_bundle),
        total_items,
    )

    if dry_run:
        return {
            "dry_run": True,
            "regions": len(regions_data),
            "projects": len(projects_bundle),
            "items": total_items,
            "logs": source_logs,
        }

    loader = MySQLLoader()
    db_stats = loader.save_pipeline_output(
        regions_data=regions_data,
        projects_bundle=projects_bundle,
        source_logs=source_logs,
    )
    return {"dry_run": False, **db_stats}


def start_scheduler() -> None:
    """Menjalankan penjadwal otomatis harian pukul 01:00 WIB menggunakan APScheduler."""
    from apscheduler.schedulers.blocking import BlockingScheduler
    from apscheduler.triggers.cron import CronTrigger

    _load_env()
    scheduler = BlockingScheduler(timezone="Asia/Jakarta")
    scheduler.add_job(
        run_once,
        trigger=CronTrigger(hour=1, minute=0, timezone="Asia/Jakarta"),
        id="kawaluangkita_daily_scrape",
        name="Pipeline Scraping Harian KawalUangKita (01:00 WIB)",
        replace_existing=True,
    )
    logger.info("Penjadwal APScheduler aktif. Pipeline akan berjalan setiap hari pukul 01:00 WIB.")
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Penjadwal dihentikan.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Pipeline Scraping Otomatis & Kepatuhan Regulasi KawalUangKita"
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Jalankan pipeline satu kali lalu keluar (eksekusi manual).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Proses scraping & analisis tanpa menulis ke MySQL.",
    )
    parser.add_argument(
        "--no-live",
        action="store_true",
        help="Langsung gunakan dataset terbuka fallback tanpa probe HTTP live.",
    )
    parser.add_argument(
        "--regions",
        nargs="+",
        choices=["jakarta", "bandung", "surabaya"],
        default=None,
        help="Batasi wilayah target (default: jakarta bandung surabaya).",
    )
    args = parser.parse_args()

    if args.once or args.dry_run:
        result = run_once(
            regions=args.regions,
            dry_run=args.dry_run,
            live_probe=False if args.no_live else None,
        )
        logger.info("Ringkasan Eksekusi: %s", result)
    else:
        start_scheduler()


if __name__ == "__main__":
    main()
