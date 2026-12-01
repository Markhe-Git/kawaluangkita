"""
Mesin Komparasi Harga Otomatis KawalUangKita.

Menghitung selisih persentase antara `apbd_unit_price` terhadap harga acuan
pasar Inaproc / E-Katalog LKPP (`inaproc_unit_price`) dengan klasifikasi
Civic Traffic-Light:
  - Selisih <= 10%         -> 'wajar' (Hijau)
  - Selisih > 10% s.d. 30% -> 'dicek' (Kuning)
  - Selisih > 30%          -> 'flag'  (Merah / Indikasi Mark-Up)
"""

from __future__ import annotations

from typing import Dict, List, Tuple


def _fmt_comma(value: float, decimals: int = 1) -> str:
    """Memformat angka desimal dengan koma ala Indonesia tanpa nol ekor tak perlu."""
    formatted = f"{value:.{decimals}f}"
    if "." in formatted:
        formatted = formatted.rstrip("0").rstrip(".")
    return formatted.replace(".", ",")


def format_idr_short(amount: float, unit_suffix: str = "") -> str:
    """Memformat nominal rupiah ringkas (T / M / Jt / Rb) ramah warga."""
    val = float(amount or 0)
    if val >= 1_000_000_000_000:
        base = f"Rp{_fmt_comma(val / 1_000_000_000_000, 2)} T"
    elif val >= 1_000_000_000:
        base = f"Rp{_fmt_comma(val / 1_000_000_000, 2)} M"
    elif val >= 1_000_000:
        base = f"Rp{_fmt_comma(val / 1_000_000, 1)} Jt"
    elif val >= 1_000:
        base = f"Rp{_fmt_comma(val / 1_000, 1)} Rb"
    else:
        base = f"Rp{int(round(val))}"
    return f"{base}{unit_suffix}" if unit_suffix else base


def compute_diff_pct(apbd_unit_price: float, inaproc_unit_price: float) -> float:
    """Menghitung persentase selisih harga APBD terhadap harga acuan Inaproc."""
    apbd = float(apbd_unit_price or 0)
    ref = float(inaproc_unit_price or 0)
    if ref <= 0:
        return 0.0
    diff = ((apbd - ref) / ref) * 100.0
    return round(diff, 2)


def classify_price_status(diff_pct: float) -> str:
    """Mengklasifikasikan kewajaran harga berdasarkan ambang batas selisih."""
    if diff_pct > 30.0:
        return "flag"
    if diff_pct > 10.0:
        return "dicek"
    return "wajar"


def format_item_diff_label(diff_pct: float, status: str) -> str:
    """Membuat label status & selisih singkat untuk baris rincian item."""
    rounded = int(round(diff_pct))
    if status == "flag":
        return f"+{rounded}% (Mark-Up)"
    if status == "dicek":
        return f"+{rounded}% (Perlu Cek)"
    return "Wajar"


def format_project_status_label(diff_pct: float, status: str, custom_note: str = "") -> str:
    """Membuat label status paket pengadaan untuk tabel Jelajah Belanja."""
    if custom_note and status == "wajar" and diff_pct <= 1.0:
        return custom_note
    rounded = int(round(diff_pct))
    if status == "flag":
        return f"Indikasi Mark-Up (+{rounded}%)"
    if status == "dicek":
        return f"Perlu Dicek (+{rounded}%)"
    if rounded > 0:
        return f"Wajar (+{rounded}%)"
    return custom_note or "Wajar (0%)"


def analyze_item(raw_item: Dict) -> Dict:
    """Menganalisis satu item rincian dan melengkapi harga teks, diff_pct, dan status."""
    qty = max(1, int(raw_item.get("qty") or 1))
    apbd_price = float(raw_item.get("apbd_unit_price") or 0)
    inaproc_price = float(raw_item.get("inaproc_unit_price") or apbd_price)
    unit_suffix = raw_item.get("unit_suffix", "")

    diff_pct = compute_diff_pct(apbd_price, inaproc_price)
    status = classify_price_status(diff_pct)

    apbd_text = raw_item.get("apbd_price_text") or format_idr_short(apbd_price, unit_suffix)
    inaproc_text = raw_item.get("inaproc_price_text") or format_idr_short(inaproc_price, unit_suffix)

    return {
        "item_name": raw_item["item_name"],
        "spec_kak": raw_item.get("spec_kak", "-"),
        "qty": qty,
        "apbd_unit_price": round(apbd_price, 2),
        "apbd_price_text": apbd_text,
        "inaproc_unit_price": round(inaproc_price, 2),
        "inaproc_price_text": inaproc_text,
        "diff_pct": diff_pct,
        "status": status,
        "diff_label": format_item_diff_label(diff_pct, status),
    }


def analyze_project(raw_project: Dict, analyzed_items: List[Dict]) -> Tuple[Dict, List[Dict]]:
    """
    Menghitung agregat proyek (nilai kontrak, nilai benchmark Inaproc, diff_pct, status)
    dari daftar item yang sudah dianalisis.
    """
    items = [analyze_item(it) for it in analyzed_items]

    total_apbd_from_items = sum(it["apbd_unit_price"] * it["qty"] for it in items)
    total_bench_from_items = sum(it["inaproc_unit_price"] * it["qty"] for it in items)

    contract_amount = float(raw_project.get("contract_amount") or total_apbd_from_items or 0)
    if raw_project.get("benchmark_amount"):
        benchmark_amount = float(raw_project["benchmark_amount"])
    elif total_apbd_from_items > 0 and contract_amount > 0 and total_bench_from_items > 0:
        ratio = total_bench_from_items / total_apbd_from_items
        benchmark_amount = round(contract_amount * ratio, 2)
    else:
        benchmark_amount = contract_amount

    diff_pct = compute_diff_pct(contract_amount, benchmark_amount)
    status = classify_price_status(diff_pct)

    # Jika ada item berstatus flag dengan selisih besar namun agregat belum flag, pastikan konsisten
    max_item_diff = max((it["diff_pct"] for it in items), default=diff_pct)
    if status == "wajar" and any(it["status"] == "flag" for it in items) and max_item_diff > 30:
        status = "flag"
        diff_pct = max(diff_pct, round(max_item_diff * 0.65, 2))

    contract_text = raw_project.get("contract_text") or format_idr_short(contract_amount)
    benchmark_text = raw_project.get("benchmark_text") or format_idr_short(benchmark_amount)

    analyzed_project = {
        "tender_id": raw_project["tender_id"],
        "region_code": raw_project["region_code"],
        "sector_code": raw_project["sector_code"],
        "title": raw_project["title"],
        "description": raw_project.get("description", ""),
        "contract_amount": round(contract_amount, 2),
        "contract_text": contract_text,
        "benchmark_amount": round(benchmark_amount, 2),
        "benchmark_text": benchmark_text,
        "diff_pct": diff_pct,
        "vendor_name": raw_project.get("vendor_name", "Rekanan Terverifikasi LPSE"),
        "status": status,
        "status_label": format_project_status_label(
            diff_pct, status, raw_project.get("custom_status_note", "")
        ),
        "source_portal": raw_project.get("source_portal", "SIRUP LKPP + LPSE + Inaproc"),
    }
    return analyzed_project, items
