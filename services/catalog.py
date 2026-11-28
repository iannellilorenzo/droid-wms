from __future__ import annotations

import re
import sqlite3
from typing import Any

from config import TARGET_RULES
from database import parse_specs_json

RE_LENOVO_YOGA = re.compile(r"\b(?:yoga|yslim\w*)\b", re.IGNORECASE)
RE_LENOVO_SLIM5 = re.compile(r"(?:ideapad\s*slim\s*5|ip\s*slim\s*5|ipslim5\w*|ip5[a-z0-9]*|slim\s*5)\b", re.IGNORECASE)
RE_LENOVO_GAMING = re.compile(r"\b(?:loq|loqess\w*|legion)\b", re.IGNORECASE)
RE_HP_OMNIBOOK = re.compile(r"\bomni\s*book\b", re.IGNORECASE)
RE_AMD_CPU = re.compile(r"\b(?:amd|ryzen|ryz\d*)\b", re.IGNORECASE)
RE_INTEL_SERIES3_CODE = re.compile(r"\b(?:core(?:\s+ultra)?|ultra|ci?|u)\s*[3579]\s*-?\s*3\d{2}[a-z0-9]*\b", re.IGNORECASE)
RE_INTEL_SERIES3_TEXT = re.compile(r"\b(?:serie\s*3|series\s*3|3[aª]\s*serie)\b", re.IGNORECASE)


def normalize_pim(raw: Any) -> str | None:
    digits = re.sub(r"\D", "", str(raw or ""))
    if not digits:
        return None
    return digits.zfill(6) if len(digits) < 6 else digits


def is_valid_gtin_checksum(digits: str) -> bool:
    if not digits.isdigit() or len(digits) not in (8, 12, 13, 14):
        return False
    body = digits[:-1]
    check = int(digits[-1])
    total = 0
    for idx, ch in enumerate(reversed(body)):
        weight = 3 if idx % 2 == 0 else 1
        total += int(ch) * weight
    expected = (10 - (total % 10)) % 10
    return check == expected


def normalize_ean(raw: Any, *, enforce_checksum: bool = False) -> str | None:
    digits = re.sub(r"\D", "", str(raw or ""))
    if not digits:
        return None
    if len(digits) == 12:
        # UPC-A valido: verifica checksum a 12 cifre prima di normalizzare a 13 (GTIN-13)
        if enforce_checksum and not is_valid_gtin_checksum(digits):
            return None
        digits = "0" + digits
    if enforce_checksum and not is_valid_gtin_checksum(digits):
        return None
    return digits


def parse_price(raw: Any) -> float | None:
    if raw is None:
        return None
    text = str(raw).strip().replace("€", "").replace(" ", "")
    if not text or text.upper() in ("N/A", "NA", "NONE", "NULL", "-"):
        return None
    if "," in text and "." in text:
        text = text.replace(".", "").replace(",", ".")
    elif "," in text:
        text = text.replace(",", ".")
    try:
        val = round(float(text), 2)
        return val if val >= 0 else None
    except ValueError:
        return None


def extract_metadata(titolo: str, specs: dict[str, str], codice_mw: str | None, ean: str | None) -> dict[str, Any]:
    brand = (specs.get("Marchio") or "").strip().upper()
    full_text = f"{titolo} {specs.get('Modello', '')} {' '.join(specs.values())}".strip()
    low = full_text.lower()

    if not brand:
        for candidate in ("LENOVO", "HP", "ASUS", "ACER", "MSI", "APPLE", "SAMSUNG", "DELL", "MICROSOFT"):
            if re.search(rf"\b{candidate}\b", full_text, re.IGNORECASE):
                brand = candidate
                break

    is_tablet = bool(re.search(r"\b(?:tab|ideatab|ipad|galaxy\s*tab|matepad)\b", full_text, re.IGNORECASE))
    is_monitor = bool(re.search(r"\b(?:monwled|monitor|l24-4c)\b", full_text, re.IGNORECASE))
    categoria = "Monitor" if is_monitor else ("Tablet" if is_tablet else "Computer")

    cpu_brand = ""
    if RE_AMD_CPU.search(full_text):
        cpu_brand = "AMD"
    elif re.search(r"\b(?:intel|core|ultra|i[3579]-|u[579]-|c[3579]-|n100|n200)\b", full_text, re.IGNORECASE):
        cpu_brand = "Intel"
    elif re.search(r"\b(?:snapdragon|qualcomm|qx[12]|x2p|mediatek|mtk|mdk|apple\s*m\d)\b", full_text, re.IGNORECASE):
        cpu_brand = "ARM"

    gpu_match = re.search(r"\b(RTX\s*\d{4}(?:\s*Ti)?|GTX\s*\d{4}|RX\s*\d{4}[A-Z]*)\b", full_text, re.IGNORECASE)
    gpu_dedicata = gpu_match.group(1).upper().replace("  ", " ") if gpu_match else ""

    screen = ""
    scr_match = re.search(
        r"\b(10[,.]1|11(?:[,.]1)?|12[,.]1|12[,.]7|13(?:[,.]3)?|14|15(?:[,.]6)?|16|17[,.]3|23|24|27)\s*(?:P|\"|''|POLLICI)?\b",
        full_text,
        re.IGNORECASE,
    )
    if scr_match:
        screen = scr_match.group(1).replace(",", ".") + '"'

    ram = ""
    ssd = ""
    combo = re.search(r"\b(4|8|12|16|24|32|64)\s*\+\s*(64|128|256|512|1024|1TB|2TB)\b", full_text, re.IGNORECASE)
    if combo:
        ram = f"{combo.group(1)} GB"
        s_val = combo.group(2).upper()
        ssd = s_val if "TB" in s_val else ("1 TB" if s_val == "1024" else f"{s_val} GB")
    else:
        ram_m = re.search(r"\b(4|8|12|16|24|32|64)\s*(?:GB)?\s+(?:64|128|256|512|1\+512|1024)\b", full_text, re.IGNORECASE)
        if ram_m:
            ram = f"{ram_m.group(1)} GB"
        ssd_m = re.search(r"\b(64|128|256|512|1\+512|1024|1TB|2TB)\b", full_text, re.IGNORECASE)
        if ssd_m:
            s_val = ssd_m.group(1).upper()
            ssd = "1 TB" if s_val in ("1024", "1TB") else (s_val if "TB" in s_val else f"{s_val} GB")

    targets: list[str] = []
    if brand == "LENOVO":
        if categoria == "Computer":
            if RE_LENOVO_YOGA.search(full_text) or RE_LENOVO_SLIM5.search(full_text) or RE_LENOVO_GAMING.search(full_text):
                targets.append("lenovo")
        elif categoria == "Tablet":
            mw_clean = (codice_mw or "").strip().lower()
            ean_clean = (ean or "").strip().lower()
            if any(
                (mw_clean and mw_clean == tok) or (ean_clean and ean_clean == tok) or (tok in low)
                for tok in TARGET_RULES.lenovo_tablet_tokens
            ):
                targets.append("lenovo")

    if brand == "HP" and RE_HP_OMNIBOOK.search(full_text):
        targets.append("hp")

    is_not_amd = cpu_brand != "AMD" and not RE_AMD_CPU.search(full_text)
    has_s3_code = bool(RE_INTEL_SERIES3_CODE.search(full_text))
    has_s3_text = (cpu_brand == "Intel" or "intel" in low) and bool(RE_INTEL_SERIES3_TEXT.search(full_text))
    if is_not_amd and (has_s3_code or has_s3_text):
        targets.append("intel")

    return {
        "marchio": brand,
        "categoria": categoria,
        "modello": specs.get("Modello", ""),
        "cpu_brand": cpu_brand,
        "gpu_dedicata": gpu_dedicata,
        "screen": screen,
        "ram": ram,
        "ssd": ssd,
        "targets": targets,
    }


def serialize_product(row: sqlite3.Row) -> dict[str, Any]:
    specs = parse_specs_json(row["specifiche"])
    codice_mw = row["codice_mw"]
    ean = row["ean"]
    titolo = row["titolo"]
    meta = extract_metadata(titolo, specs, codice_mw, ean)
    giacenza = int(row["giacenza"] or 0)
    giacenza_base = int(row["giacenza_base"] or 0)
    return {
        "id": int(row["id"]),
        "codice_mw": codice_mw,
        "ean": ean,
        "titolo": titolo,
        "specs": specs,
        "prezzo": float(row["prezzo"]) if row["prezzo"] is not None else None,
        "giacenza": giacenza,
        "giacenza_base": giacenza_base,
        "delta_oggi": giacenza - giacenza_base,
        "esposto": bool(row["esposto"]),
        "meta": meta,
        "updated_at": row["updated_at"],
    }
