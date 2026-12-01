"""
Loader Database MySQL untuk Pipeline Scraping KawalUangKita.

Menyimpan dan memperbarui hasil scraping serta cross-matching ke MySQL
menggunakan upsert (`ON DUPLICATE KEY UPDATE` berdasarkan `tender_id`)
dan mencatat status eksekusi setiap sumber ke tabel `scrape_logs`.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List, Optional

import mysql.connector
from mysql.connector import Error as MySQLError

logger = logging.getLogger("kawaluangkita.db_loader")


class MySQLLoader:
    """Pengelola penyimpanan transaksional hasil pipeline ke MySQL."""

    def __init__(self) -> None:
        use_ssl = os.getenv("DB_SSL", "false").lower() in ("1", "true", "yes")
        self.config = {
            "host": os.getenv("DB_HOST", "127.0.0.1"),
            "port": int(os.getenv("DB_PORT", "3306")),
            "user": os.getenv("DB_USER", "root"),
            "password": os.getenv("DB_PASSWORD", ""),
            "database": os.getenv("DB_NAME", "kawal_uang_kita"),
            "charset": "utf8mb4",
            "use_unicode": True,
            "ssl_disabled": not use_ssl,
        }

    def get_connection(self):
        return mysql.connector.connect(**self.config)

    def upsert_region_and_sectors(self, cursor, region_data: Dict[str, Any]) -> int:
        """Upsert data agregat wilayah dan 12 sektornya."""
        region_sql = """
            INSERT INTO regions (
                code, name, fiscal_year, total_text,
                planned_amount, realized_amount, remaining_amount,
                realization_pct, summary_json
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
                name = VALUES(name),
                fiscal_year = VALUES(fiscal_year),
                total_text = VALUES(total_text),
                planned_amount = VALUES(planned_amount),
                realized_amount = VALUES(realized_amount),
                remaining_amount = VALUES(remaining_amount),
                realization_pct = VALUES(realization_pct),
                summary_json = VALUES(summary_json),
                updated_at = CURRENT_TIMESTAMP
        """
        cursor.execute(
            region_sql,
            (
                region_data["code"],
                region_data["name"],
                int(region_data.get("fiscal_year", 2025)),
                region_data["total_text"],
                float(region_data["planned_amount"]),
                float(region_data["realized_amount"]),
                float(region_data["remaining_amount"]),
                float(region_data["realization_pct"]),
                json.dumps(region_data.get("summary", []), ensure_ascii=False),
            ),
        )

        sector_sql = """
            INSERT INTO sectors (
                region_code, sector_code, emoji, icon, name, full_name,
                budget_text, plan_text, actual_text, pct, status_text,
                bar_class, focus, tag, featured
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
                emoji = VALUES(emoji),
                icon = VALUES(icon),
                name = VALUES(name),
                full_name = VALUES(full_name),
                budget_text = VALUES(budget_text),
                plan_text = VALUES(plan_text),
                actual_text = VALUES(actual_text),
                pct = VALUES(pct),
                status_text = VALUES(status_text),
                bar_class = VALUES(bar_class),
                focus = VALUES(focus),
                tag = VALUES(tag),
                featured = VALUES(featured)
        """
        upserted_sectors = 0
        for sec in region_data.get("sectors", []):
            cursor.execute(
                sector_sql,
                (
                    sec["region_code"],
                    sec["sector_code"],
                    sec["emoji"],
                    sec["icon"],
                    sec["name"],
                    sec["full_name"],
                    sec["budget_text"],
                    sec["plan_text"],
                    sec["actual_text"],
                    float(sec["pct"]),
                    sec["status_text"],
                    sec.get("bar_class", ""),
                    sec["focus"],
                    sec["tag"],
                    1 if sec.get("featured") else 0,
                ),
            )
            upserted_sectors += 1
        return upserted_sectors

    def upsert_project_with_items(
        self, cursor, project: Dict[str, Any], items: List[Dict[str, Any]]
    ) -> int:
        """Upsert satu paket pengadaan berdasarkan `tender_id` beserta seluruh item rinciannya."""
        project_sql = """
            INSERT INTO projects (
                tender_id, region_code, sector_code, title, description,
                contract_amount, contract_text, benchmark_amount, benchmark_text,
                diff_pct, vendor_name, status, status_label, source_portal
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
                region_code = VALUES(region_code),
                sector_code = VALUES(sector_code),
                title = VALUES(title),
                description = VALUES(description),
                contract_amount = VALUES(contract_amount),
                contract_text = VALUES(contract_text),
                benchmark_amount = VALUES(benchmark_amount),
                benchmark_text = VALUES(benchmark_text),
                diff_pct = VALUES(diff_pct),
                vendor_name = VALUES(vendor_name),
                status = VALUES(status),
                status_label = VALUES(status_label),
                source_portal = VALUES(source_portal),
                scraped_at = CURRENT_TIMESTAMP
        """
        cursor.execute(
            project_sql,
            (
                project["tender_id"],
                project["region_code"],
                project["sector_code"],
                project["title"],
                project["description"],
                float(project["contract_amount"]),
                project["contract_text"],
                float(project["benchmark_amount"]),
                project["benchmark_text"],
                float(project["diff_pct"]),
                project["vendor_name"],
                project["status"],
                project["status_label"],
                project["source_portal"],
            ),
        )

        cursor.execute(
            "SELECT id FROM projects WHERE tender_id = %s LIMIT 1",
            (project["tender_id"],),
        )
        row = cursor.fetchone()
        if not row:
            raise RuntimeError(f"Gagal mengambil ID proyek untuk tender_id={project['tender_id']}")
        project_id = int(row[0])

        # Sinkronkan item rincian agar selalu mutakhir tanpa duplikasi
        cursor.execute("DELETE FROM project_items WHERE project_id = %s", (project_id,))

        item_sql = """
            INSERT INTO project_items (
                project_id, item_name, spec_kak, qty,
                apbd_unit_price, apbd_price_text,
                inaproc_unit_price, inaproc_price_text,
                diff_pct, status, diff_label
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        item_tuples = [
            (
                project_id,
                it["item_name"],
                it["spec_kak"],
                int(it["qty"]),
                float(it["apbd_unit_price"]),
                it["apbd_price_text"],
                float(it["inaproc_unit_price"]),
                it["inaproc_price_text"],
                float(it["diff_pct"]),
                it["status"],
                it["diff_label"],
            )
            for it in items
        ]
        if item_tuples:
            cursor.executemany(item_sql, item_tuples)
        return project_id

    def insert_scrape_log(
        self,
        cursor,
        *,
        source_name: str,
        region_code: Optional[str],
        records_fetched: int,
        records_upserted: int,
        status: str,
        error_message: Optional[str],
    ) -> None:
        sql = """
            INSERT INTO scrape_logs (
                source_name, region_code, records_fetched,
                records_upserted, status, error_message
            )
            VALUES (%s, %s, %s, %s, %s, %s)
        """
        cursor.execute(
            sql,
            (
                source_name,
                region_code,
                int(records_fetched),
                int(records_upserted),
                status,
                error_message,
            ),
        )

    def save_pipeline_output(
        self,
        *,
        regions_data: List[Dict[str, Any]],
        projects_bundle: List[tuple[Dict[str, Any], List[Dict[str, Any]]]],
        source_logs: List[Dict[str, Any]],
    ) -> Dict[str, int]:
        """Menyimpan seluruh output pipeline ke MySQL dalam satu transaksi atomik."""
        conn = None
        stats = {"regions": 0, "sectors": 0, "projects": 0, "items": 0, "logs": 0}
        try:
            conn = self.get_connection()
            conn.autocommit = False
            cursor = conn.cursor()

            for reg in regions_data:
                sec_count = self.upsert_region_and_sectors(cursor, reg)
                stats["regions"] += 1
                stats["sectors"] += sec_count

            active_tenders_by_region: Dict[str, List[str]] = {}
            for proj, items in projects_bundle:
                self.upsert_project_with_items(cursor, proj, items)
                active_tenders_by_region.setdefault(proj["region_code"], []).append(proj["tender_id"])
                stats["projects"] += 1
                stats["items"] += len(items)

            # Bersihkan paket usang (mis. sisa fallback lama) yang sudah tidak ada di hasil sync terbaru
            for reg_code, tender_ids in active_tenders_by_region.items():
                if tender_ids:
                    placeholders = ", ".join(["%s"] * len(tender_ids))
                    cursor.execute(
                        f"DELETE FROM projects WHERE region_code = %s AND tender_id NOT IN ({placeholders})",
                        [reg_code, *tender_ids],
                    )

            for log_entry in source_logs:
                self.insert_scrape_log(
                    cursor,
                    source_name=log_entry["source_name"],
                    region_code=log_entry["region_code"],
                    records_fetched=log_entry["records_fetched"],
                    records_upserted=log_entry["records_upserted"],
                    status=log_entry["status"],
                    error_message=log_entry.get("error_message"),
                )
                stats["logs"] += 1

            conn.commit()
            logger.info(
                "Sukses commit ke MySQL: %d wilayah, %d sektor, %d proyek, %d item, %d log.",
                stats["regions"],
                stats["sectors"],
                stats["projects"],
                stats["items"],
                stats["logs"],
            )
            return stats
        except MySQLError as exc:
            if conn:
                conn.rollback()
            logger.error("Kesalahan MySQL saat menyimpan hasil pipeline: %s", exc)
            raise
        finally:
            if conn and conn.is_connected():
                conn.close()
