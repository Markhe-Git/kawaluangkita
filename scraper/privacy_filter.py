"""
Modul Penyaring Kepatuhan UU PDP (UU No. 27 Tahun 2022).

Menyensor pola data pribadi individu (NIK 16 digit, NPWP pribadi, nomor HP/telepon,
alamat rumah pribadi, nomor rekening pribadi, serta surel pribadi) sebelum data
disimpan ke database publik, tanpa menyensor nama badan usaha (PT/CV/Perumda)
maupun nama instansi pemerintah sesuai mandat keterbukaan UU KIP (UU No. 14/2008).
"""

from __future__ import annotations

import re
from typing import Any

CORPORATE_OR_AGENCY_PREFIX = re.compile(
    r"^\s*(PT|CV|UD|PD|PO|FA|Firma|Perumda|BUMD|BUMN|Koperasi|Yayasan|"
    r"Dinas|Suku Dinas|Sudin|Badan|Kantor|Sekretariat|Kementerian|Kelurahan|Kecamatan)\b",
    re.IGNORECASE,
)

# NIK 16 digit Indonesia (kode provinsi 11..92 di 2 digit awal)
NIK_PATTERN = re.compile(
    r"(?<!#)(?<!RUP-)(?<!LPSE-)"
    r"\b(?:1[1-9]|2[1-9]|3[1-6]|5[1-3]|6[1-5]|7[1-6]|8[1-2]|9[1-2])\d{14}\b"
)

# NPWP pribadi (terlabel atau format 15 digit xx.xxx.xxx.x-xxx.xxx saat bukan badan usaha)
NPWP_LABELED_PATTERN = re.compile(
    r"\bNPWP\s*(?:Pribadi|Individu|Pemilik)?\s*[:#\-]?\s*\d{2}\.?\d{3}\.?\d{3}\.?\d-?\d{3}\.?\d{3}\b",
    re.IGNORECASE,
)
NPWP_FORMATTED_PATTERN = re.compile(r"\b\d{2}\.\d{3}\.\d{3}\.\d-\d{3}\.\d{3}\b")

# Nomor telepon/HP Indonesia (+628..., 628..., 08..., atau label Telp/HP/WA)
PHONE_MOBILE_PATTERN = re.compile(
    r"(?:(?:\+?62|0)8[1-9][0-9\-\.\s]{6,12}\b)"
    r"|(?:(?:No\.?\s*)?(?:HP|Telp|Telepon|WA|WhatsApp)\s*[:#\-]?\s*(?:\+?62|0)[0-9\-\.\s]{7,14})",
    re.IGNORECASE,
)

# Alamat rumah pribadi (berpola domisili/RT-RW individu)
HOME_ADDRESS_PATTERN = re.compile(
    r"(?:(?:Alamat\s*(?:Rumah|Pribadi|Tinggal)|Domisili)\s*[:\-]?\s*[^;\n]{6,100})"
    r"|(?:\b(?:Jl\.?|Jalan|Gg\.?|Gang)\s+[A-Za-z0-9\.\s]{3,40}\s+(?:No\.?\s*\d+[A-Za-z]?\s*)?RT\.?\s*\d{1,3}\s*/\s*RW\.?\s*\d{1,3}[^;\n]{0,50})",
    re.IGNORECASE,
)

# Nomor rekening bank pribadi
BANK_ACCOUNT_PATTERN = re.compile(
    r"\b(?:No\.?\s*Rek(?:ening)?(?:\s*Pribadi)?|Rekening\s*Pribadi|Bank\s*(?:BRI|BCA|BNI|Mandiri)\s*a\.?n\.?)\s*[:#\-]?\s*\d[\d\-\s]{7,20}",
    re.IGNORECASE,
)

# Email pribadi (domain publik non-instansi)
PERSONAL_EMAIL_PATTERN = re.compile(
    r"\b[A-Za-z0-9._%+-]+@(?:gmail|yahoo|ymail|hotmail|outlook|live|icloud)\.[A-Za-z]{2,}(?:\.[A-Za-z]{2,})?\b",
    re.IGNORECASE,
)


def is_public_entity_name(value: str) -> bool:
    """Memeriksa apakah teks diawali penanda badan usaha atau instansi publik."""
    return bool(CORPORATE_OR_AGENCY_PREFIX.search(value or ""))


def sanitize_text(text: str, *, preserve_corporate_npwp: bool = False) -> str:
    """Menyensor PII individu pada string sesuai UU PDP tanpa merusak entitas publik."""
    if not text or not isinstance(text, str):
        return text

    cleaned = text
    cleaned = NIK_PATTERN.sub("[NIK-DISENSOR-UUPDP]", cleaned)
    cleaned = BANK_ACCOUNT_PATTERN.sub("[REKENING-PRIBADI-DISENSOR-UUPDP]", cleaned)
    cleaned = PHONE_MOBILE_PATTERN.sub("[KONTAK-PRIBADI-DISENSOR-UUPDP]", cleaned)
    cleaned = PERSONAL_EMAIL_PATTERN.sub("[EMAIL-PRIBADI-DISENSOR-UUPDP]", cleaned)
    cleaned = HOME_ADDRESS_PATTERN.sub("[ALAMAT-PRIBADI-DISENSOR-UUPDP]", cleaned)
    cleaned = NPWP_LABELED_PATTERN.sub("[NPWP-PRIBADI-DISENSOR-UUPDP]", cleaned)

    if not preserve_corporate_npwp and not is_public_entity_name(cleaned):
        cleaned = NPWP_FORMATTED_PATTERN.sub("[NPWP-PRIBADI-DISENSOR-UUPDP]", cleaned)

    return cleaned


def sanitize_vendor_name(vendor_name: str) -> str:
    """
    Membersihkan nama pemenang tender agar tetap menampilkan nama badan usaha/PT/CV
    secara utuh (UU KIP), namun menyensor bila ada data pribadi (HP/NIK/NPWP pribadi).
    """
    if not vendor_name:
        return "Rekanan Terverifikasi LPSE"

    cleaned = sanitize_text(vendor_name, preserve_corporate_npwp=is_public_entity_name(vendor_name))
    # Hapus sisa tanda baca menggantung jika ada sensor di akhir nama perusahaan
    cleaned = re.sub(r"\s*[-–|•]\s*\[[A-Z\-]+\]\s*$", "", cleaned).strip()
    return cleaned or "Rekanan Terverifikasi LPSE"


def sanitize_record(data: Any) -> Any:
    """Menyaring struktur dict/list secara rekursif sebelum penyimpanan ke database."""
    if isinstance(data, dict):
        result = {}
        for key, val in data.items():
            if key in ("vendor_name", "vendor"):
                result[key] = sanitize_vendor_name(str(val)) if val is not None else val
            else:
                result[key] = sanitize_record(val)
        return result
    if isinstance(data, list):
        return [sanitize_record(item) for item in data]
    if isinstance(data, str):
        return sanitize_text(data)
    return data
