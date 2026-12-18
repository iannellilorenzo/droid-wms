from __future__ import annotations

import re
import sqlite3
from typing import Any

from config import TARGET_RULES
from database import parse_specs_json

# Lenovo
RE_LENOVO_YOGA = re.compile(r"\b(?:yoga|yslim\w*)\b", re.IGNORECASE)
# Solo "Slim 5" esplicito (IdeaPad Slim 5, IP Slim 5, IPSLIM5, Slim 5i/5x): la vecchia "ip5..." senza \b
# faceva entrare nel Target anche l'IdeaPad 5i 2-in-1 (sigla "IP5I").
RE_LENOVO_SLIM5 = re.compile(r"\b(?:(?:ideapad|ip)\s*)?slim\s*5[ix]?\b", re.IGNORECASE)
RE_LENOVO_GAMING = re.compile(r"\b(?:loq|loqess\w*|legion)\b", re.IGNORECASE)

# HP OmniBook 5 / 7 / X (esclude OmniBook 3)
RE_HP_OMNIBOOK_57X = re.compile(r"\bomni\s*book\s*(5|7|x)\b|\bomnib\s*(5|7|x)\b", re.IGNORECASE)

# CPU & GPU
RE_AMD_CPU = re.compile(r"\b(?:amd|ryzen|ryz\d*|ry\d)\b", re.IGNORECASE)
RE_INTEL_SERIES3_CODE = re.compile(r"\b(?:core(?:\s+ultra)?|ultra|ci?|u)\s*[3579]\s*-?\s*3\d{2}[a-z0-9]*\b", re.IGNORECASE)
RE_INTEL_SERIES3_TEXT = re.compile(r"\b(?:serie\s*3|series\s*3|3[aª]\s*serie)\b", re.IGNORECASE)
RE_GPU_DEDICATED = re.compile(
    r"\b(RTX\s*\d{4}(?:\s*(?:Ti|SUPER))*|GTX\s*\d{4}(?:\s*Ti)?|RX\s*\d{4}(?:\s*(?:XTX|XT|GRE|S|M))?|ARC\s*[AB]\d{3}M?)(?![A-Z0-9])",
    re.IGNORECASE,
)

# Monitor: parole chiave esplicite + sigle monitor Lenovo tipo "L24-4C", "L27i-40", "G27-30"
RE_MONITOR = re.compile(r"\b(?:monwled|monitor|mon\s?led)\b", re.IGNORECASE)
RE_LENOVO_MONITOR_CODE = re.compile(r"\b[lgqtd]\d{2}[a-z]?-\d{1,2}[a-z]?\b", re.IGNORECASE)

# Pollici ammessi (portatili, tablet, AIO)
SCREEN_SIZES = (
    r"10[,.][19]|11(?:[,.][15])?|12[,.][147]|13(?:[,.][346])?|14(?:[,.][05])?|15(?:[,.][36])?"
    r"|16(?:[,.]1)?|17(?:[,.]3)?|18|23[,.]8|24|27"
)
# 1) esplicito: 15,6" / 15.6'' / 14 pollici / 11 in / sigle tablet MW "10,1P", "13P"
RE_SCREEN_EXPLICIT = re.compile(rf"\b({SCREEN_SIZES})\s*(?:\"|''|pollici\b|inch(?:es)?\b|in\b|P\b)", re.IGNORECASE)
# 2) marcatore MW "SH <pollici>"
RE_SCREEN_SH = re.compile(rf"\bSH\s+({SCREEN_SIZES})(?![\d,.])", re.IGNORECASE)
# 3) misura nel nome commerciale ("Katana 15 HX", "Vivobook 16", HP "14-kh0003"), mai "16 GB"
RE_SCREEN_MODEL_NAME = re.compile(r"(?<![\w.,-])(1[0-8])(?=\s|$|-[a-z])(?!\s*(?:GB|TB)\b)", re.IGNORECASE)
# Coppia RAM/STORAGE tipica delle sigle MW: quei segmenti non sono nomi commerciali
RE_MEMORY_PAIR = re.compile(r"\b(?:4|6|8|12|16|24|32|64)\s*[+ ]\s*(?:64|128|256|512|1024|1|2)(?![0-9])")
# 4) numero finale di una sigla MW ("... RTX3050-6 15"), cercato sul singolo segmento del titolo
RE_SCREEN_TRAILING = re.compile(rf"(?:^|\s)({SCREEN_SIZES})\s*$", re.IGNORECASE)
# 5) AIO: pollici subito dopo la coppia RAM/STORAGE ("... 16 512 27 RYZ5-...")
RE_SCREEN_AFTER_MEMORY = re.compile(
    r"\b(?:4|8|12|16|24|32|64)\s+(?:128|256|512|1024|1|2)\s+(2[2-7](?:[,.]\d)?)(?![\d,.])", re.IGNORECASE
)
# 6) solo misure con decimali, mai seguite da GB/TB (un "16" nudo è quasi sempre la RAM)
RE_SCREEN_DECIMAL = re.compile(
    r"\b(10[,.][19]|11[,.][15]|12[,.][147]|13[,.][346]|14[,.][05]|15[,.][36]|16[,.]1|17[,.]3|23[,.]8)(?!\s*(?:GB|TB)\b)(?![\d])",
    re.IGNORECASE,
)

# Storage / RAM helpers
VALID_RAM_SIZES = {"4", "8", "12", "16", "24", "32", "64"}
STORAGE_MAP = {
    "64": "64 GB",
    "128": "128 GB",
    "256": "256 GB",
    "512": "512 GB",
    "1024": "1 TB",
    "1": "1 TB",
    "1TB": "1 TB",
    "2": "2 TB",
    "2048": "2 TB",
    "2TB": "2 TB",
}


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
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", text):
        # "1.299" nei CSV italiani è 1299 €, non 1,30 €
        text = text.replace(".", "")
    try:
        val = round(float(text), 2)
        return val if val >= 0 else None
    except ValueError:
        return None


def detect_canonical_brand(titolo: str, specs: dict[str, str]) -> str:
    raw_brand = (specs.get("Marchio") or "").strip().upper()
    full_text = f"{raw_brand} {titolo} {specs.get('Modello', '')} {specs.get('Sigla completa', '')}".upper()

    # Sub-brand accorpati ai rispettivi marchi madre
    if raw_brand in ("HYPERX", "OMEN", "VICTUS", "OMNIBOOK") or re.search(r"\b(?:HP|HYPERX|OMEN|VICTUS|OMNIBOOK)\b", full_text):
        return "HP"
    if raw_brand in ("LOQ", "LEGION", "IDEAPAD", "YOGA") or re.search(r"\b(?:LENOVO|LOQ|LEGION|IDEAPAD)\b", full_text):
        return "LENOVO"
    if raw_brand in ("ROG", "TUF", "VIVOBOOK", "ZENBOOK") or re.search(r"\b(?:ASUS|VIVOBOOK|ZENBOOK|TUF)\b", full_text):
        return "ASUS"
    if raw_brand in ("ASPIRE", "PREDATOR", "NITRO", "SWIFT") or re.search(r"\b(?:ACER|ASPIRE|PREDATOR|NITRO)\b", full_text):
        return "ACER"
    if raw_brand in ("GALAXY",) or re.search(r"\b(?:SAMSUNG|GALAXY\s*BOOK|GALAXY\s*TAB)\b", full_text):
        return "SAMSUNG"
    if raw_brand in ("KATANA", "CYBORG", "VECTOR") or re.search(r"\b(?:MSI|KATANA|CYBORG)\b", full_text):
        return "MSI"
    if raw_brand in ("GRAM",) or re.search(r"\b(?:LG|GRAM)\b", full_text):
        return "LG"
    for candidate in ("APPLE", "DELL", "MICROSOFT", "HUAWEI"):
        if raw_brand == candidate or re.search(rf"\b{candidate}\b", full_text):
            return candidate
    return raw_brand


def _parse_lenovo_memory(full_text: str) -> tuple[str, str]:
    """Parser Lenovo originale."""
    ram = ""
    ssd = ""
    # (?![0-9]) invece di \b: nelle sigle tablet lo storage è attaccato al resto ("8+256WF")
    combo = re.search(r"\b(4|6|8|12|16|24|32|64)\s*\+\s*(64|128|256|512|1024|1TB|2TB)(?![0-9])", full_text, re.IGNORECASE)
    if combo:
        ram = f"{combo.group(1)} GB"
        s_val = combo.group(2).upper()
        ssd = s_val if "TB" in s_val else ("1 TB" if s_val == "1024" else f"{s_val} GB")
        return ram, ssd

    ram_m = re.search(r"\b(4|8|12|16|24|32|64)\s*(?:GB)?\s+(?:64|128|256|512|1\+512|1024)\b", full_text, re.IGNORECASE)
    if ram_m:
        ram = f"{ram_m.group(1)} GB"
    ssd_m = re.search(r"\b(64|128|256|512|1\+512|1024|1TB|2TB)\b", full_text, re.IGNORECASE)
    if ssd_m:
        s_val = ssd_m.group(1).upper()
        ssd = "1 TB" if s_val in ("1024", "1TB") else (s_val if "TB" in s_val else f"{s_val} GB")
    return ram, ssd


def _parse_mw_sigla_memory(brand: str, sigla: str, full_text: str) -> tuple[str, str]:
    """
    Parser specifico per sigle commerciali di HP (inclusi HyperX/Omen), Asus, Acer, Samsung, MSI, LG.
    Gestisce pattern come:
      - 'HP 14-KH0003 RYZ7 32 1' -> RAM 32 GB, SSD 1 TB
      - 'ASUS S14 S3407 SQX1 16 1 SQX1-26 100 SH 14' -> RAM 16 GB, SSD 1 TB
      - 'SAM GB6P 16 U7 32 1 U7-356 SH 16' -> RAM 32 GB, SSD 1 TB (evita che 16 pollici venga letto come RAM)
      - 'ACER AG15-72P C5 32 512 C5-120U SH 15' -> RAM 32 GB, SSD 512 GB
    """
    ram = ""
    ssd = ""

    # Pattern primario: <CPU_TOKEN> <RAM> <STORAGE>
    cpu_mem = re.search(
        r"\b(?:N100|N200|N300|N305|CEL|MKOM|MKT|MDK|MTK|I[3579]|C[3579]|U[579]|RYZ[3579]|RY[3579]|SQX[12]|QX[12]|GX[12]|M[1-5])\s+"
        r"(4|8|12|16|24|32|64)\s+"
        r"(64|128|256|512|1024|2048|1TB|2TB|1|2)\b",
        sigla or full_text,
        re.IGNORECASE,
    )
    if cpu_mem:
        r_val = cpu_mem.group(1)
        s_val = cpu_mem.group(2).upper()
        if r_val in VALID_RAM_SIZES and s_val in STORAGE_MAP:
            return f"{r_val} GB", STORAGE_MAP[s_val]

    # Fallback generico: coppia <RAM> <STORAGE> non preceduta da "SH" (screen height/pollici)
    pair = re.search(
        r"(?<!SH\s)\b(4|8|12|16|24|32|64)\s+(64|128|256|512|1024|2048|1TB|2TB|1|2)(?=\s|$)",
        sigla or full_text,
        re.IGNORECASE,
    )
    if pair:
        r_val = pair.group(1)
        s_val = pair.group(2).upper()
        if r_val in VALID_RAM_SIZES and s_val in STORAGE_MAP:
            ram = f"{r_val} GB"
            ssd = STORAGE_MAP[s_val]

    return ram, ssd


def _full_text(titolo: str, specs: dict[str, str]) -> str:
    return f"{titolo} {specs.get('Modello', '')} {' '.join(specs.values())}".strip()


def get_hp_omnibook_bucket(titolo: str, specs: dict[str, str]) -> str:
    """Restituisce 'OmniBook 5', 'OmniBook 7', 'OmniBook X' oppure 'Altri HP'.

    Usa lo stesso testo e la stessa regex del Target HP, così bucket del report e Target coincidono.
    """
    m = RE_HP_OMNIBOOK_57X.search(_full_text(titolo, specs))
    if not m:
        return "Altri HP"
    tier = (m.group(1) or m.group(2) or "").upper()
    if tier in ("5", "7", "X"):
        return f"OmniBook {tier}"
    return "Altri HP"


def _title_segments(titolo: str, specs: dict[str, str]) -> list[str]:
    """Segmenti del titolo e sigle su cui ha senso cercare il numero finale dei pollici."""
    segments = re.split(r"\s+—\s+|[()]", titolo or "")
    segments += [specs.get("Sigla completa", ""), specs.get("Modello", "")]
    return [seg.strip() for seg in segments if seg and seg.strip()]


def extract_screen(titolo: str, specs: dict[str, str], full_text: str) -> str:
    for regex in (RE_SCREEN_EXPLICIT, RE_SCREEN_SH):
        m = regex.search(full_text)
        if m:
            return m.group(1).replace(",", ".") + '"'
    for segment in _title_segments(titolo, specs):
        if segment == specs.get("Sigla completa") or RE_MEMORY_PAIR.search(segment):
            continue
        m = RE_SCREEN_MODEL_NAME.search(segment)
        if m:
            return m.group(1) + '"'
    for segment in _title_segments(titolo, specs):
        m = RE_SCREEN_TRAILING.search(segment)
        if m:
            return m.group(1).replace(",", ".") + '"'
    for regex in (RE_SCREEN_AFTER_MEMORY, RE_SCREEN_DECIMAL):
        m = regex.search(full_text)
        if m:
            return m.group(1).replace(",", ".") + '"'
    return ""


def extract_metadata(titolo: str, specs: dict[str, str], codice_mw: str | None, ean: str | None) -> dict[str, Any]:
    brand = detect_canonical_brand(titolo, specs)
    sigla = specs.get("Sigla completa", "")
    full_text = _full_text(titolo, specs)
    low = full_text.lower()

    is_tablet = bool(re.search(r"\b(?:tab|ideatab|ipad|galaxy\s*tab|matepad)\b", full_text, re.IGNORECASE))
    is_monitor = bool(RE_MONITOR.search(full_text)) or (brand == "LENOVO" and bool(RE_LENOVO_MONITOR_CODE.search(full_text)))
    categoria = "Monitor" if is_monitor else ("Tablet" if is_tablet else "Computer")

    # CPU brand
    cpu_brand = ""
    if RE_AMD_CPU.search(full_text):
        cpu_brand = "AMD"
    elif re.search(r"\b(?:intel|core|ultra|i[3579]-|u[579]-|c[3579]-|n100|n200|n300|n305|cel)\b", full_text, re.IGNORECASE):
        cpu_brand = "Intel"
    elif re.search(r"\b(?:snapdragon|qualcomm|qx[12]|sqx[12]|x2p|mediatek|mtk|mdk|mkt|mkom|apple\s*m\d)\b", full_text, re.IGNORECASE):
        cpu_brand = "ARM"

    # GPU dedicata
    gpu_match = RE_GPU_DEDICATED.search(full_text)
    gpu_dedicata = (
        re.sub(r"^(RTX|GTX|RX|ARC)\s*", r"\1 ", re.sub(r"\s+", " ", gpu_match.group(1).upper()).strip())
        if gpu_match
        else ""
    )

    # Display: esplicito > SH > numero finale sigla > AIO dopo RAM/SSD > misure decimali
    screen = extract_screen(titolo, specs, full_text)

    # RAM e Storage per marchio
    if brand == "LENOVO":
        ram, ssd = _parse_lenovo_memory(full_text)
    else:
        ram, ssd = _parse_mw_sigla_memory(brand, sigla, full_text)

    # Target classification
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

    # Target HP: SOLO OmniBook 5, 7 oppure X (esclude OmniBook 3)
    hp_bucket = get_hp_omnibook_bucket(titolo, specs) if brand == "HP" else ""
    if brand == "HP" and hp_bucket != "Altri HP":
        targets.append("hp")

    # Target Intel 3ª serie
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
        "hp_bucket": hp_bucket,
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
        "tavolo": int(row["tavolo"]) if row["tavolo"] is not None else None,
        "lato": row["lato"] or None,
        "posizione": int(row["posizione"]) if row["posizione"] is not None else None,
        "note": row["note"] or "",
        "meta": meta,
        "updated_at": row["updated_at"],
    }
