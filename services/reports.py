from __future__ import annotations

from datetime import date
from typing import Any

from config import SETTINGS
from services.catalog import detect_canonical_brand, extract_metadata, get_hp_omnibook_bucket, parse_specs_json


def _fmt_price(val: Any) -> str:
    if val is None:
        return "N/A"
    return f"€ {float(val):.2f}".replace(".", ",")


def _clean_model_label(row: dict[str, Any], brand: str) -> str:
    specs = parse_specs_json(row.get("specifiche"))
    modello = (specs.get("Modello") or "").strip()
    if modello:
        if brand and not modello.upper().startswith(brand):
            return f"{brand.title() if brand != 'HP' else 'HP'} {modello}"
        return modello
    titolo = str(row.get("titolo") or "").strip()
    first_part = titolo.split("—")[0].strip()
    return first_part or titolo


def build_daily_reports(sales_rows: list[dict[str, Any]], previous_days_movements: int = 0) -> dict[str, Any]:
    today_str = date.today().strftime("%d/%m/%Y")
    # Le righe non configurate in .env (PROMOTER_NAME, STORE_NAME, SHIFT_HOURS) vengono omesse
    header_lines = []
    if SETTINGS.promoter_name:
        header_lines.append(f"Promoter: {SETTINGS.promoter_name}")
    if SETTINGS.store_name:
        header_lines.append(f"Punto Vendita: {SETTINGS.store_name}")
    date_line = f"Data: {today_str}"
    if SETTINGS.shift_hours:
        date_line += f" | Orario: {SETTINGS.shift_hours}"
    header = "\n".join([*header_lines, date_line])

    lenovo_items: list[dict[str, Any]] = []
    intel_items: list[dict[str, Any]] = []
    hp_buckets: dict[str, list[dict[str, Any]]] = {
        "OmniBook 5": [],
        "OmniBook 7": [],
        "OmniBook X": [],
        "Altri HP": [],
    }

    for r in sales_rows:
        specs = parse_specs_json(r.get("specifiche"))
        titolo = str(r.get("titolo") or "")
        pim = str(r.get("codice_mw") or "N/D")
        ean = r.get("ean")
        qty = int(r.get("qty_venduta") or 0)
        if qty <= 0:
            continue

        prezzo = float(r["prezzo"]) if r.get("prezzo") is not None else None
        meta = extract_metadata(titolo, specs, pim, ean)
        brand = detect_canonical_brand(titolo, specs)
        model_label = _clean_model_label(r, brand)
        targets = meta.get("targets") or []

        item = {
            "modello": model_label,
            "pim": pim,
            "prezzo": prezzo,
            "prezzo_fmt": _fmt_price(prezzo),
            "quantita": qty,
        }

        if "lenovo" in targets:
            lenovo_items.append(item)

        if "intel" in targets:
            intel_items.append(item)

        if brand == "HP":
            bucket = get_hp_omnibook_bucket(titolo, specs)
            hp_buckets[bucket].append(item)

    def format_promoter_text(title: str, items: list[dict[str, Any]]) -> str:
        lines = [title, header, "-" * 34]
        if not items:
            lines.append("Nessuna vendita registrata oggi.")
            return "\n".join(lines)
        for it in items:
            lines.append(
                f"• {it['modello']}\n"
                f"  PIM: {it['pim']} | Prezzo: {it['prezzo_fmt']} | Quantità: {it['quantita']}"
            )
        return "\n".join(lines)

    hp_sections: list[dict[str, Any]] = []
    hp_lines = ["REPORT VENDUTO HP", header, "-" * 34]
    for section_name in ("OmniBook 5", "OmniBook 7", "OmniBook X", "Altri HP"):
        sec_items = hp_buckets[section_name]
        priced_items = [it for it in sec_items if it["prezzo"] is not None]
        missing_price = len(sec_items) - len(priced_items)
        # Media semplice: un voto per modello venduto (somma prezzi / numero modelli)
        avg_price = (
            round(sum(it["prezzo"] for it in priced_items) / len(priced_items), 2) if priced_items else None
        )
        # Media ponderata sulle unità: sum(P_i * Q_i) / sum(Q_i), il prezzo medio per pezzo venduto
        units = sum(it["quantita"] for it in priced_items)
        weighted_price = (
            round(sum(it["prezzo"] * it["quantita"] for it in priced_items) / units, 2) if units else None
        )
        avg_fmt = _fmt_price(avg_price)
        weighted_fmt = _fmt_price(weighted_price)

        hp_sections.append(
            {
                "categoria": section_name,
                "items": sec_items,
                "media_prezzo": avg_price,
                "media_prezzo_fmt": avg_fmt,
                "media_ponderata": weighted_price,
                "media_ponderata_fmt": weighted_fmt,
                "prezzi_mancanti": missing_price,
            }
        )

        hp_lines.append(f"\n[{section_name.upper()}]")
        if not sec_items:
            hp_lines.append("  Nessun modello venduto.")
        else:
            for it in sec_items:
                hp_lines.append(f"  • {it['modello']} — {it['prezzo_fmt']} (Q.tà: {it['quantita']})")
        if weighted_price is not None and weighted_price != avg_price:
            hp_lines.append(f"  Media prezzo {section_name}: {avg_fmt} (per pezzo venduto: {weighted_fmt})")
        else:
            hp_lines.append(f"  Media prezzo {section_name}: {avg_fmt}")
        if missing_price:
            hp_lines.append(f"  ({missing_price} modelli senza prezzo esclusi dalla media)")

    return {
        "meta": {
            "promoter": SETTINGS.promoter_name,
            "store": SETTINGS.store_name,
            "date": today_str,
            "hours": SETTINGS.shift_hours,
            "movimenti_giorni_precedenti": int(previous_days_movements),
        },
        "lenovo": {
            "items": lenovo_items,
            "text": format_promoter_text("REPORT VENDUTO LENOVO", lenovo_items),
        },
        "intel": {
            "items": intel_items,
            "text": format_promoter_text("REPORT VENDUTO INTEL 3ª SERIE", intel_items),
        },
        "hp": {
            "sections": hp_sections,
            "text": "\n".join(hp_lines),
        },
    }
