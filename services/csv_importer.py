from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass

from database import DB_LOCK, db, parse_specs_json
from services.catalog import normalize_ean, normalize_pim, parse_price


@dataclass
class ImportSummary:
    inseriti: int = 0
    aggiornati: int = 0
    saltati: int = 0


def import_mediaworld_csv(raw_bytes: bytes) -> ImportSummary:
    text = raw_bytes.decode("utf-8-sig", errors="replace")
    sample = text[:2048]
    delimiter = ";" if sample.count(";") > sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)

    if not reader.fieldnames:
        raise ValueError("File CSV vuoto o intestazione mancante")

    summary = ImportSummary()
    spec_cols = ("Stato", "Marchio", "Modello", "Sigla completa", "B.O.", "Processore", "RAM", "SSD", "Display", "Scheda video")

    with DB_LOCK, db.connect() as conn:
        with conn:
            for row in reader:
                if not row or all(not (v or "").strip() for v in row.values()):
                    continue

                codice_mw = normalize_pim(row.get("Codice PIM") or row.get("PIM") or row.get("Codice MW"))
                ean = normalize_ean(row.get("EAN") or row.get("Codice EAN"))

                modello = (row.get("Modello") or "").strip()
                sigla = (row.get("Sigla completa") or row.get("Descrizione") or "").strip()
                marchio = (row.get("Marchio") or "").strip()

                titolo_parts = [p for p in (marchio, modello, sigla) if p]
                titolo = " — ".join(dict.fromkeys(titolo_parts)) if titolo_parts else ""
                if not titolo:
                    summary.saltati += 1
                    continue

                try:
                    giacenza = max(0, int(float((row.get("Giacenza") or row.get("Giac.") or "0").strip().replace(",", "."))))
                except ValueError:
                    giacenza = 0

                prezzo = parse_price(row.get("Prezzo EUR") or row.get("Prezzo"))
                esp_raw = (row.get("Esposti") or "").strip().upper()
                esposto_new = 1 if esp_raw in ("SI", "SÌ", "1", "TRUE", "YES") else 0

                specs = {
                    col: row[col].strip()
                    for col in spec_cols
                    if row.get(col) and row[col].strip()
                }

                existing = None
                if codice_mw:
                    existing = conn.execute(
                        "SELECT id, specifiche, esposto FROM prodotti WHERE codice_mw = ?",
                        (codice_mw,),
                    ).fetchone()
                if not existing and ean:
                    existing = conn.execute(
                        "SELECT id, specifiche, esposto FROM prodotti WHERE ean = ?",
                        (ean,),
                    ).fetchone()

                if existing:
                    merged_specs = parse_specs_json(existing["specifiche"])
                    merged_specs.update(specs)
                    esposto_upd = esposto_new if esp_raw else int(existing["esposto"] or 0)

                    if prezzo is not None:
                        conn.execute(
                            f"""
                            UPDATE prodotti
                               SET titolo = ?, specifiche = ?, {db.price_column} = ?,
                                   giacenza = ?, giacenza_base = ?, esposto = ?,
                                   codice_mw = COALESCE(?, codice_mw),
                                   ean = COALESCE(?, ean),
                                   updated_at = CURRENT_TIMESTAMP
                             WHERE id = ?
                            """,
                            (
                                titolo,
                                json.dumps(merged_specs, ensure_ascii=False),
                                prezzo,
                                giacenza,
                                giacenza,
                                esposto_upd,
                                codice_mw,
                                ean,
                                existing["id"],
                            ),
                        )
                    else:
                        conn.execute(
                            """
                            UPDATE prodotti
                               SET titolo = ?, specifiche = ?,
                                   giacenza = ?, giacenza_base = ?, esposto = ?,
                                   codice_mw = COALESCE(?, codice_mw),
                                   ean = COALESCE(?, ean),
                                   updated_at = CURRENT_TIMESTAMP
                             WHERE id = ?
                            """,
                            (
                                titolo,
                                json.dumps(merged_specs, ensure_ascii=False),
                                giacenza,
                                giacenza,
                                esposto_upd,
                                codice_mw,
                                ean,
                                existing["id"],
                            ),
                        )
                    summary.aggiornati += 1
                else:
                    conn.execute(
                        f"""
                        INSERT INTO prodotti (codice_mw, ean, titolo, specifiche, {db.price_column}, giacenza, giacenza_base, esposto)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            codice_mw,
                            ean,
                            titolo,
                            json.dumps(specs, ensure_ascii=False),
                            prezzo,
                            giacenza,
                            giacenza,
                            esposto_new,
                        ),
                    )
                    summary.inseriti += 1

    return summary
