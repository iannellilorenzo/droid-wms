from __future__ import annotations

import csv
import io
import json
import sqlite3
from dataclasses import dataclass, field

from database import DB_LOCK, INTEGRITY_ERROR_MARKER, DomainError, db, parse_specs_json
from services.catalog import normalize_ean, normalize_pim, parse_price

MAX_CSV_BYTES = 5 * 1024 * 1024
MAX_ERROR_DETAILS = 20
SPEC_COLS = (
    "Stato", "Marchio", "Modello", "Sigla completa", "B.O.",
    "Processore", "RAM", "SSD", "Display", "Scheda video",
)
TRUE_VALUES = ("SI", "SÌ", "1", "TRUE", "YES")


class RowConflict(Exception):
    """Riga CSV incoerente con i dati esistenti: viene scartata e riportata all'utente."""


@dataclass(frozen=True)
class ImportSummary:
    inseriti: int = 0
    aggiornati: int = 0
    saltati: int = 0
    errori: int = 0
    dettagli_errori: tuple[str, ...] = field(default_factory=tuple)


def decode_csv_bytes(raw_bytes: bytes) -> str:
    """UTF-8 (con o senza BOM); se non lo è, è quasi sempre un export Excel in Windows-1252."""
    try:
        return raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw_bytes.decode("cp1252", errors="replace")


def _cell(row: dict, *names: str) -> str:
    for name in names:
        value = row.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _parse_qty(raw: str) -> int:
    try:
        return max(0, int(float(raw.replace(",", ".") or "0")))
    except ValueError:
        return 0


def _import_row(conn: sqlite3.Connection, row: dict) -> str:
    """Importa una riga. Ritorna 'inserito', 'aggiornato' o 'saltato'."""
    codice_mw = normalize_pim(_cell(row, "Codice PIM", "PIM", "Codice MW") or None)
    ean = normalize_ean(_cell(row, "EAN", "Codice EAN") or None)

    modello = _cell(row, "Modello")
    sigla = _cell(row, "Sigla completa", "Descrizione")
    marchio = _cell(row, "Marchio")
    titolo_parts = [p for p in (marchio, modello, sigla) if p]
    titolo = " — ".join(dict.fromkeys(titolo_parts)) if titolo_parts else ""
    if not titolo:
        return "saltato"

    giacenza = _parse_qty(_cell(row, "Giacenza", "Giac."))
    prezzo = parse_price(_cell(row, "Prezzo EUR", "Prezzo") or None)
    esp_raw = _cell(row, "Esposti", "Esposto").upper()
    esposto_new = 1 if esp_raw in TRUE_VALUES else 0
    specs = {col: _cell(row, col) for col in SPEC_COLS if _cell(row, col)}

    existing = None
    if codice_mw:
        existing = conn.execute(
            "SELECT id, specifiche, esposto, giacenza, giacenza_base FROM prodotti WHERE codice_mw = ?",
            (codice_mw,),
        ).fetchone()
    if not existing and ean:
        existing = conn.execute(
            "SELECT id, specifiche, esposto, giacenza, giacenza_base, codice_mw FROM prodotti WHERE ean = ?",
            (ean,),
        ).fetchone()
        if existing and codice_mw and existing["codice_mw"] and existing["codice_mw"] != codice_mw:
            # Stesso EAN ma PIM diverso: prima il PIM del prodotto esistente veniva sostituito
            # in silenzio. Probabile errore nel file (o EAN riassegnato): meglio fermarsi e dirlo.
            raise RowConflict(f"EAN già associato al PIM {existing['codice_mw']}, nel file c'è {codice_mw}")

    if not existing:
        conn.execute(
            f"""
            INSERT INTO prodotti (codice_mw, ean, titolo, specifiche, {db.price_column}, giacenza, giacenza_base, esposto, note)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, '')
            """,
            (codice_mw, ean, titolo, json.dumps(specs, ensure_ascii=False), prezzo, giacenza, giacenza, esposto_new),
        )
        return "inserito"

    merged_specs = parse_specs_json(existing["specifiche"])
    merged_specs.update(specs)
    esposto_upd = esposto_new if esp_raw in TRUE_VALUES else int(existing["esposto"] or 0)
    # Mantiene la variazione di oggi (giacenza - giacenza_base): prima l'import la azzerava
    # e le vendite già segnate sparivano dal badge del prodotto.
    delta_oggi = int(existing["giacenza"] or 0) - int(existing["giacenza_base"] or 0)
    giacenza_base = max(0, giacenza - delta_oggi)

    price_sql = f"{db.price_column} = ?," if prezzo is not None else ""
    price_args: tuple = (prezzo,) if prezzo is not None else ()
    conn.execute(
        f"""
        UPDATE prodotti
           SET titolo = ?, specifiche = ?, {price_sql}
               giacenza = ?, giacenza_base = ?, esposto = ?,
               codice_mw = COALESCE(?, codice_mw),
               ean = COALESCE(?, ean),
               updated_at = CURRENT_TIMESTAMP
         WHERE id = ?
        """,
        (
            titolo, json.dumps(merged_specs, ensure_ascii=False), *price_args,
            giacenza, giacenza_base, esposto_upd, codice_mw, ean, existing["id"],
        ),
    )
    return "aggiornato"


def _describe_integrity_error(exc: sqlite3.IntegrityError) -> str:
    message = str(exc)
    if INTEGRITY_ERROR_MARKER in message:
        return "valori non validi"
    if "UNIQUE" in message.upper():
        return "PIM o EAN già usato da un altro prodotto"
    return "vincolo del database non rispettato"


def import_inventory_csv(raw_bytes: bytes) -> ImportSummary:
    if len(raw_bytes) > MAX_CSV_BYTES:
        raise DomainError(f"File CSV troppo grande (max {MAX_CSV_BYTES // (1024 * 1024)} MB)", 413)

    text = decode_csv_bytes(raw_bytes)
    sample = text[:2048]
    delimiter = ";" if sample.count(";") > sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)

    if not reader.fieldnames:
        raise DomainError("File CSV vuoto o intestazione mancante", 400)
    # "Giacenza " o " EAN" negli export Excel non venivano riconosciuti
    reader.fieldnames = [(name or "").strip() for name in reader.fieldnames]

    counts = {"inserito": 0, "aggiornato": 0, "saltato": 0}
    errori: list[str] = []

    db.ensure_initialized()
    with DB_LOCK, db.connect() as conn:
        with conn:
            # Transazione esplicita: senza, il primo SAVEPOINT aprirebbe e il RELEASE
            # chiuderebbe una transazione per ogni riga, e l'import non sarebbe più atomico.
            conn.execute("BEGIN IMMEDIATE")
            for row in reader:
                if not any(isinstance(v, str) and v.strip() for v in row.values()):
                    continue
                # Una riga che viola un vincolo (PIM/EAN duplicato, valori non validi) viene
                # scartata da sola: prima faceva fallire e annullare l'intero import.
                conn.execute("SAVEPOINT csv_row")
                try:
                    outcome = _import_row(conn, row)
                except (sqlite3.IntegrityError, RowConflict) as exc:
                    conn.execute("ROLLBACK TO csv_row")
                    conn.execute("RELEASE csv_row")
                    titolo = _cell(row, "Modello", "Sigla completa", "Descrizione", "Codice PIM", "PIM") or "?"
                    motivo = str(exc) if isinstance(exc, RowConflict) else _describe_integrity_error(exc)
                    errori.append(f"Riga {reader.line_num} ({titolo[:40]}): {motivo}")
                    continue
                conn.execute("RELEASE csv_row")
                counts[outcome] += 1

    return ImportSummary(
        inseriti=counts["inserito"],
        aggiornati=counts["aggiornato"],
        saltati=counts["saltato"],
        errori=len(errori),
        dettagli_errori=tuple(errori[:MAX_ERROR_DETAILS]),
    )
