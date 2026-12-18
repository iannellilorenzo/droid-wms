from __future__ import annotations

import os
import sqlite3
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path

from database import Database, DomainError, ProductRepository
from services.catalog import extract_metadata, is_valid_gtin_checksum, normalize_ean
from services.csv_importer import import_inventory_csv
from services.reports import build_daily_reports
import database as db_module
import services.csv_importer as importer_module


@contextmanager
def raw_conn(path, uri=False):
    """Connessione SQLite di test: commit a fine blocco e chiusura garantita."""
    conn = sqlite3.connect(str(path), uri=uri)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


class TestCatalogAndTargets(unittest.TestCase):
    def test_gtin_checksum_validation(self):
        self.assertTrue(is_valid_gtin_checksum("0199276800732"))
        self.assertTrue(is_valid_gtin_checksum("198155121869"))
        self.assertFalse(is_valid_gtin_checksum("0199276800739"))
        self.assertEqual(normalize_ean("198155121869", enforce_checksum=True), "0198155121869")
        self.assertIsNone(normalize_ean("198155121860", enforce_checksum=True))

    def test_hp_target_5_7_x_excludes_3(self):
        omni3 = extract_metadata(
            "HP — OmniBook 3 16-by0008nlx — HP OMNIB3 RYZ7 8 512 RYZ7-160 SH 16",
            {"Marchio": "HP"},
            "589627",
            None,
        )
        self.assertEqual(omni3["targets"], [])

        omni5 = extract_metadata(
            "HP — OmniBook 5 NGAI 16-bp0015nlx — HP 16-bp0015n RY5 16 512 RYZ5-330 SH 16",
            {"Marchio": "HP"},
            "589790",
            None,
        )
        self.assertEqual(omni5["targets"], ["hp"])
        self.assertEqual(omni5["ram"], "16 GB")
        self.assertEqual(omni5["ssd"], "512 GB")

        omni7 = extract_metadata(
            "HP — OMNIBOOK 7 NGAI 14-KH0003NLX — HP 14-KH0003 RYZ7 32 1",
            {"Marchio": "HP"},
            "591774",
            None,
        )
        self.assertEqual(omni7["targets"], ["hp"])
        self.assertEqual(omni7["ram"], "32 GB")
        self.assertEqual(omni7["ssd"], "1 TB")

        omnix = extract_metadata("HP — Omnibook X", {"Marchio": "HP"}, "591786", None)
        self.assertEqual(omnix["targets"], ["hp"])

    def test_multi_brand_parser_and_hyperx_omen(self):
        hyperx = extract_metadata(
            "HP — HyperX OMEN Gaming 15-gb0013nlx — HP 15-GB0013 RYZ9 16 1 RYZ9-8940HX RTX5060-8 15",
            {"Marchio": "HYPERX"},
            "589860",
            None,
        )
        self.assertEqual(hyperx["marchio"], "HP")
        self.assertEqual(hyperx["ram"], "16 GB")
        self.assertEqual(hyperx["ssd"], "1 TB")
        self.assertEqual(hyperx["gpu_dedicata"], "RTX 5060")

        sam = extract_metadata(
            "SAMSUNG — Galaxy Book6 Pro — SAM GB6P 16 U7 32 1 U7-356 SH 16",
            {"Marchio": "SAMSUNG"},
            "564002",
            None,
        )
        self.assertEqual(sam["ram"], "32 GB")
        self.assertEqual(sam["ssd"], "1 TB")
        self.assertEqual(sam["screen"], '16"')

        exact_156 = extract_metadata('ASUS — Vivobook 15.6" — ASUS F1504 C5 8 512', {"Marchio": "ASUS"}, "575276", None)
        self.assertEqual(exact_156["screen"], '15.6"')


class TestRepositoryAndReports(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.test_db = Database(base / "test.db", base / "backups")
        self.test_db.init_schema()
        self.repo = ProductRepository(self.test_db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_notes_and_hp_report_simple_average(self):
        p1 = self.repo.create(
            codice_mw="589790",
            ean="0821844656341",
            titolo="HP — OmniBook 5 NGAI 16",
            prezzo=700.0,
            giacenza=5,
            note="Scatola in corsia 2",
        )
        p2 = self.repo.create(
            codice_mw="589130",
            ean="0821844657454",
            titolo="HP — OmniBook 5 Flip 14",
            prezzo=900.0,
            giacenza=4,
        )
        self.assertEqual(p1["note"], "Scatola in corsia 2")

        # Vende 3 pezzi di p1 e 1 pezzo di p2: media semplice = (700 + 900) / 2 = 800.0
        self.repo.adjust_quantity(int(p1["id"]), -3)
        self.repo.adjust_quantity(int(p2["id"]), -1)

        reports = build_daily_reports(self.repo.get_today_sales_rows())
        omni5_sec = next(s for s in reports["hp"]["sections"] if s["categoria"] == "OmniBook 5")
        self.assertEqual(len(omni5_sec["items"]), 2)
        self.assertEqual(omni5_sec["media_prezzo"], 800.0)
        # Ponderata sulle unità: (700*3 + 900*1) / 4 = 750.0
        self.assertEqual(omni5_sec["media_ponderata"], 750.0)
        self.assertEqual(omni5_sec["prezzi_mancanti"], 0)
        self.assertIn("Media prezzo OmniBook 5: € 800,00 (per pezzo venduto: € 750,00)", reports["hp"]["text"])

    def test_tavoli_defaults_rename_and_validation(self):
        tavoli = self.repo.list_tavoli()
        self.assertEqual([t["id"] for t in tavoli], [1, 2, 3, 4, 5, 6])
        self.assertTrue(all(t["nome"] for t in tavoli))
        updated = self.repo.update_tavoli([
            {"id": 1, "nome": "  Gaming Pro  "},      # spazi tolti
            {"id": 2, "nome": "X" * 100},              # troncato
            {"id": 3, "nome": "   "},                  # vuoto: ignorato
            {"id": 7, "nome": "Fuori range"},          # id inesistente: ignorato
            {"id": "abc", "nome": "id non numerico"},  # ignorato, niente 500
            "non un oggetto",                          # ignorato, niente 500
        ])
        by_id = {t["id"]: t["nome"] for t in updated}
        self.assertEqual(by_id[1], "Gaming Pro")
        self.assertEqual(by_id[2], "X" * 40)
        self.assertEqual(by_id[3], tavoli[2]["nome"])
        self.assertEqual(len(updated), 6)
        # Riavvio (init_schema di nuovo): i nomi personalizzati non tornano ai default
        self.test_db.init_schema()
        self.assertEqual(self.repo.list_tavoli()[0]["nome"], "Gaming Pro")

    def test_set_posizione_rejects_invalid_slots(self):
        pid = int(self.repo.create(codice_mw="589810", ean=None, titolo="PC slot", prezzo=None, giacenza=1)["id"])
        for tavolo, lato, pos in ((7, "interna", 1), (1, "sopra", 1), (1, "interna", 0), (1, "interna", 9)):
            with self.subTest(tavolo=tavolo, lato=lato, pos=pos):
                with self.assertRaises(DomainError) as ctx:
                    self.repo.set_posizione(pid, tavolo, lato, pos)
                self.assertEqual(ctx.exception.status_code, 400)
        with self.assertRaises(DomainError):
            self.repo.set_posizione(pid, 1, "interna", 1, resolution="sovrascrivi")
        with self.assertRaises(DomainError) as ctx:
            self.repo.set_posizione(999999, 1, "interna", 1)
        self.assertEqual(ctx.exception.status_code, 404)

    def test_movements_list_today_with_undo_flag(self):
        p = int(self.repo.create(codice_mw="589800", ean=None, titolo="PC movimenti", prezzo=500.0, giacenza=5)["id"])
        self.repo.adjust_quantity(p, -1)
        self.repo.adjust_quantity(p, -1)
        with raw_conn(self.test_db.db_path) as conn:
            conn.execute("INSERT INTO movimenti (prodotto_id, titolo_snapshot, delta, giacenza_prima, giacenza_dopo, created_at) "
                         "VALUES (?, 'ieri', -1, 9, 8, datetime('now', '-2 days'))", (p,))
        movs = self.repo.list_recent_movements()
        self.assertNotIn("ieri", [m["titolo_snapshot"] for m in movs])
        by_motivo = [(m["motivo"], m["giacenza_dopo"], m["annullabile"]) for m in movs]
        # solo l'ultimo -1 (giacenza attuale 3) è annullabile; il primo è superato, la creazione mai
        self.assertEqual(by_motivo, [("manuale", 3, 1), ("manuale", 4, 0), ("creazione", 5, 0)])

    def test_hp_average_skips_missing_prices_and_says_so(self):
        p1 = self.repo.create(codice_mw="589791", ean=None, titolo="HP — OmniBook 7 Aero 13", prezzo=1000.0, giacenza=3)
        p2 = self.repo.create(codice_mw="589792", ean=None, titolo="HP — OmniBook 7 Flip 14", prezzo=None, giacenza=3)
        self.repo.adjust_quantity(int(p1["id"]), -1)
        self.repo.adjust_quantity(int(p2["id"]), -2)
        sec = next(s for s in build_daily_reports(self.repo.get_today_sales_rows())["hp"]["sections"] if s["categoria"] == "OmniBook 7")
        self.assertEqual((sec["media_prezzo"], sec["media_ponderata"], sec["prezzi_mancanti"]), (1000.0, 1000.0, 1))


class TestBackups(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.test_db = Database(base / "test.db", base / "backups")
        self.test_db.init_schema()
        self.repo = ProductRepository(self.test_db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_online_backup_includes_wal_frames_blocked_by_reader(self):
        self.repo.create(codice_mw="100001", ean=None, titolo="Prodotto A", prezzo=10.0, giacenza=1)
        reader = sqlite3.connect(str(self.test_db.db_path))
        try:
            # Un lettore con snapshot aperto impedisce al checkpoint di riportare i frame nel file .db:
            # la vecchia copia del solo file principale avrebbe perso il prodotto B.
            reader.execute("BEGIN")
            reader.execute("SELECT COUNT(*) FROM prodotti").fetchone()
            self.repo.create(codice_mw="100002", ean=None, titolo="Prodotto B", prezzo=20.0, giacenza=2)
            backup = self.test_db.create_backup(prefix="auto")
        finally:
            reader.rollback()
            reader.close()

        self.assertTrue(backup.is_file())
        self.assertFalse(Path(f"{backup}-wal").exists())
        self.assertFalse(any(p.name.endswith(".tmp") for p in backup.parent.iterdir()))
        with raw_conn(f"file:{backup}?mode=ro", uri=True) as conn:
            titles = {r[0] for r in conn.execute("SELECT titolo FROM prodotti")}
            self.assertEqual(titles, {"Prodotto A", "Prodotto B"})
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "delete")
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        if os.name == "posix":
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)

    def test_backup_names_are_unique_within_same_second(self):
        first = self.test_db.create_backup(prefix="auto")
        second = self.test_db.create_backup(prefix="auto")
        self.assertNotEqual(first, second)
        self.assertTrue(first.is_file() and second.is_file())

    def test_rotation_keeps_manual_backups(self):
        bdir = self.test_db.backup_dir
        bdir.mkdir(parents=True, exist_ok=True)
        manual = [bdir / "inventario_PRE_V610_20261129_213950.db", bdir / "pre_vincoli_20261218_120000.db"]
        for path in manual:
            path.write_bytes(b"manuale")
            os.utime(path, (1, 1))  # i piu' vecchi in assoluto
        now = time.time()
        for i in range(35):
            path = bdir / f"chiusura_202612{i // 10 + 10:02d}_1000{i % 10:02d}.db"
            path.write_bytes(b"auto")
            os.utime(path, (now - 1000 + i, now - 1000 + i))

        removed = self.test_db.rotate_backups(keep=30)
        self.assertEqual(len(removed), 5)
        remaining = {p.name for p in bdir.glob("*.db")}
        for path in manual:
            self.assertIn(path.name, remaining)
        self.assertEqual(len([n for n in remaining if n.startswith("chiusura_")]), 30)

    def test_close_day_backup_then_reset(self):
        p = self.repo.create(codice_mw="100003", ean=None, titolo="Da vendere", prezzo=5.0, giacenza=1)
        self.repo.adjust_quantity(int(p["id"]), -1)
        backup = self.test_db.close_day_and_reset()
        self.assertTrue(backup.name.startswith("chiusura_"))
        with raw_conn(f"file:{backup}?mode=ro", uri=True) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM prodotti").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM movimenti").fetchone()[0], 2)
        self.assertEqual(self.repo.list_all(), [])


class TestIntegrityConstraints(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.db_path = base / "test.db"
        self.backup_dir = base / "backups"
        self.test_db = Database(self.db_path, self.backup_dir)
        self.test_db.init_schema()
        self.repo = ProductRepository(self.test_db)

    def tearDown(self):
        self.tmp.cleanup()

    def _objects(self):
        with raw_conn(str(self.db_path)) as conn:
            return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('index', 'trigger')")}

    def _drop_constraints(self):
        with raw_conn(str(self.db_path)) as conn:
            conn.execute(f"DROP INDEX IF EXISTS {db_module.SLOT_INDEX_NAME}")
            for name in db_module.INTEGRITY_TRIGGERS:
                conn.execute(f"DROP TRIGGER IF EXISTS {name}")

    def _new(self, pim):
        return int(self.repo.create(codice_mw=pim, ean=None, titolo=f"PC {pim}", prezzo=100.0, giacenza=2)["id"])

    def test_fresh_db_has_constraints_without_backup(self):
        objects = self._objects()
        self.assertIn(db_module.SLOT_INDEX_NAME, objects)
        for name in db_module.INTEGRITY_TRIGGERS:
            self.assertIn(name, objects)
        self.assertEqual(list(self.backup_dir.glob("*.db")), [])

    def test_migration_on_existing_data_is_preceded_by_verified_backup_and_idempotent(self):
        self._new("200001")
        self._drop_constraints()

        legacy = Database(self.db_path, self.backup_dir)
        legacy.init_schema()
        backups = list(self.backup_dir.glob("pre_vincoli_*.db"))
        self.assertEqual(len(backups), 1)
        with raw_conn(f"file:{backups[0]}?mode=ro", uri=True) as conn:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM prodotti").fetchone()[0], 1)
            names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
            self.assertNotIn(db_module.SLOT_INDEX_NAME, names)
        self.assertIn(db_module.SLOT_INDEX_NAME, self._objects())

        Database(self.db_path, self.backup_dir).init_schema()
        self.assertEqual(len(list(self.backup_dir.glob("pre_vincoli_*.db"))), 1)
        # I backup pre-migrazione non partecipano alla rotazione
        self.assertFalse(db_module.ROTATING_BACKUP_RE.match(backups[0].name))

    def test_duplicate_slots_skip_index_without_crash(self):
        a, b = self._new("200002"), self._new("200003")
        self._drop_constraints()
        with raw_conn(str(self.db_path)) as conn:
            conn.execute("UPDATE prodotti SET tavolo = 2, lato = 'interna', posizione = 3, esposto = 1 WHERE id IN (?, ?)", (a, b))

        with self.assertLogs("droid_wms.db", level="WARNING") as logs:
            Database(self.db_path, self.backup_dir).init_schema()
        self.assertTrue(any("duplicati" in line for line in logs.output))
        objects = self._objects()
        self.assertNotIn(db_module.SLOT_INDEX_NAME, objects)
        for name in db_module.INTEGRITY_TRIGGERS:
            self.assertIn(name, objects)
        with raw_conn(str(self.db_path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM prodotti WHERE tavolo = 2").fetchone()[0], 2)

    def test_triggers_reject_invalid_values(self):
        pid = self._new("200004")
        invalid_updates = [
            "UPDATE prodotti SET giacenza = -1 WHERE id = ?",
            "UPDATE prodotti SET esposto = 2 WHERE id = ?",
            "UPDATE prodotti SET tavolo = 7, lato = 'interna', posizione = 1 WHERE id = ?",
            "UPDATE prodotti SET tavolo = 1, lato = 'sopra', posizione = 1 WHERE id = ?",
            "UPDATE prodotti SET tavolo = 1, lato = 'interna', posizione = 9 WHERE id = ?",
            "UPDATE prodotti SET tavolo = 1, lato = NULL, posizione = 1 WHERE id = ?",
            "UPDATE prodotti SET lato = 'interna' WHERE id = ?",
        ]
        with raw_conn(str(self.db_path)) as conn:
            for sql in invalid_updates:
                with self.subTest(sql=sql):
                    with self.assertRaises(sqlite3.IntegrityError):
                        conn.execute(sql, (pid,))
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("INSERT INTO prodotti (titolo, giacenza) VALUES ('X', -3)")
            conn.execute("UPDATE prodotti SET prezzo = 199.0, note = 'ok' WHERE id = ?", (pid,))

    def test_unique_slot_index_blocks_second_product(self):
        a, b = self._new("200005"), self._new("200006")
        self.repo.set_posizione(a, 3, "esterna", 4, "check")
        with raw_conn(str(self.db_path)) as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE prodotti SET tavolo = 3, lato = 'esterna', posizione = 4 WHERE id = ?", (b,))

    def test_set_posizione_check_swap_replace_with_unique_index(self):
        a, b = self._new("200007"), self._new("200008")
        self.repo.set_posizione(a, 1, "interna", 1, "check")
        self.repo.set_posizione(b, 2, "esterna", 5, "check")

        res = self.repo.set_posizione(a, 2, "esterna", 5, "check")
        self.assertTrue(res["conflict"])
        self.assertEqual(res["occupant"]["id"], b)

        res = self.repo.set_posizione(a, 2, "esterna", 5, "swap")
        self.assertFalse(res["conflict"])
        pa, pb = self.repo.get_by_id(a), self.repo.get_by_id(b)
        self.assertEqual((pa["tavolo"], pa["lato"], pa["posizione"], pa["esposto"]), (2, "esterna", 5, 1))
        self.assertEqual((pb["tavolo"], pb["lato"], pb["posizione"], pb["esposto"]), (1, "interna", 1, 1))

        self.repo.set_posizione(a, 1, "interna", 1, "replace")
        pa, pb = self.repo.get_by_id(a), self.repo.get_by_id(b)
        self.assertEqual((pa["tavolo"], pa["lato"], pa["posizione"]), (1, "interna", 1))
        self.assertEqual((pb["tavolo"], pb["lato"], pb["posizione"], pb["esposto"]), (None, None, None, 0))

        with self.assertRaises(DomainError):
            self.repo.set_posizione(a, 1, "interna", 2, "boh")
        with self.assertRaises(DomainError):
            self.repo.set_posizione(a, 9, "interna", 2, "check")

    def test_set_esposto_false_clears_slot(self):
        pid = self._new("200009")
        self.repo.set_posizione(pid, 4, "interna", 8, "check")
        row = self.repo.set_esposto(pid, False)
        self.assertEqual((row["esposto"], row["tavolo"], row["lato"], row["posizione"]), (0, None, None, None))

    def test_repository_methods_initialize_lazily(self):
        lazy = Database(self.db_path.parent / "lazy.db", self.backup_dir)
        repo = ProductRepository(lazy)
        with self.assertRaises(DomainError):
            repo.get_by_id(1)
        self.assertTrue(lazy._initialized)


class TestAppSecurity(unittest.TestCase):
    """Test degli handler senza TestClient (httpx non è installato nel venv)."""

    @staticmethod
    def _request(path, query=b"", method="GET", headers=None):
        from starlette.requests import Request
        scope = {
            "type": "http",
            "method": method,
            "path": path,
            "query_string": query,
            "headers": headers or [],
            "scheme": "https",
            "server": ("test", 443),
            "client": ("127.0.0.1", 1234),
        }
        return Request(scope)

    def test_login_error_banner_is_whitelisted_and_escaped(self):
        import asyncio
        import app as app_module

        injected = b"err=%3Cmeta%20http-equiv%3Drefresh%20content%3D0%3Burl%3Dhttps%3A%2F%2Fevil%3E"
        body = asyncio.run(app_module.page_login(self._request("/login", injected))).body.decode()
        self.assertNotIn("http-equiv", body)
        self.assertNotIn("evil", body)
        self.assertNotIn("text-amber", body)

        body = asyncio.run(app_module.page_login(self._request("/login", b"err=pwd"))).body.decode()
        self.assertIn("Password errata", body)
        self.assertIn(f"v{app_module.SETTINGS.version}", body)
        self.assertIn(f"app.css?v={app_module.SETTINGS.version}", body)
        self.assertNotIn("__VERSION__", body)

    def test_unexpected_error_does_not_leak_details(self):
        import asyncio
        import app as app_module

        resp = asyncio.run(app_module.handle_unexpected_error(self._request("/api/x"), ValueError("segreto /percorso/interno")))
        self.assertEqual(resp.status_code, 500)
        self.assertNotIn("segreto", resp.body.decode())

    def test_price_input_rejects_garbage_instead_of_clearing(self):
        import app as app_module

        for raw, expected in ((None, None), ("", None), ("n/a", None), ("699,00", 699.0), ("1.299", 1299.0), ("€ 50", 50.0), (0, 0.0)):
            with self.subTest(raw=raw):
                self.assertEqual(app_module._price_input(raw), expected)
        for bad in ("abc", "12x", "-5", "nan", "inf"):
            with self.subTest(bad=bad):
                with self.assertRaises(DomainError):
                    app_module._price_input(bad)

    def test_optional_int_validation(self):
        import app as app_module

        self.assertIsNone(app_module._optional_int(None, "tavolo"))
        self.assertIsNone(app_module._optional_int("", "tavolo"))
        self.assertIsNone(app_module._optional_int("0", "tavolo"))
        self.assertEqual(app_module._optional_int("3", "tavolo"), 3)
        self.assertEqual(app_module._optional_int(5, "posizione"), 5)
        for bad in ("abc", "1.5", [1], True):
            with self.subTest(bad=bad):
                with self.assertRaises(DomainError):
                    app_module._optional_int(bad, "tavolo")


class TestAuthAndHealth(unittest.TestCase):
    def setUp(self):
        from config import SETTINGS
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = SETTINGS
        self._orig_epoch_file = SETTINGS.session_epoch_file
        object.__setattr__(SETTINGS, "session_epoch_file", Path(self.tmp.name) / ".session_epoch")

    def tearDown(self):
        object.__setattr__(self.settings, "session_epoch_file", self._orig_epoch_file)
        self.tmp.cleanup()

    def test_legacy_tokens_stay_valid_until_revoked(self):
        from services import auth
        legacy = auth._sign(f"admin:{int(time.time()) + 3600}")  # formato prima della v6.2.0
        current = auth.create_session_token()
        self.assertTrue(auth.verify_session_token(legacy))
        self.assertTrue(auth.verify_session_token(current))

        self.assertEqual(auth.revoke_all_sessions(), 1)
        self.assertFalse(auth.verify_session_token(legacy))
        self.assertFalse(auth.verify_session_token(current))
        self.assertTrue(auth.verify_session_token(auth.create_session_token()))

    def test_tampered_or_expired_tokens_are_rejected(self):
        from services import auth
        token = auth.create_session_token()
        self.assertFalse(auth.verify_session_token(token[:-1] + ("0" if token[-1] != "0" else "1")))
        self.assertFalse(auth.verify_session_token(auth._sign(f"admin:{int(time.time()) - 1}:0")))
        self.assertFalse(auth.verify_session_token(auth._sign(f"guest:{int(time.time()) + 60}:0")))
        self.assertFalse(auth.verify_session_token(None))

    def test_only_salted_hashes_are_accepted(self):
        from werkzeug.security import generate_password_hash
        from services import auth
        self.assertTrue(auth._verify_secret("segreta", generate_password_hash("segreta")))
        self.assertFalse(auth._verify_secret("segreta", "segreta"))  # in chiaro nel .env
        import hashlib
        self.assertFalse(auth._verify_secret("segreta", hashlib.sha256(b"segreta").hexdigest()))
        self.assertFalse(auth._verify_secret("segreta", ""))

    def test_rate_limit_is_per_key(self):
        from services import auth
        for _ in range(auth.MAX_ATTEMPTS):
            auth.record_failed_login("pin:10.0.0.9")
        self.assertFalse(auth.check_rate_limit("pin:10.0.0.9"))
        self.assertTrue(auth.check_rate_limit("login:10.0.0.9"))
        auth.clear_failed_logins("pin:10.0.0.9")
        self.assertTrue(auth.check_rate_limit("pin:10.0.0.9"))

    def test_health_reports_db_state(self):
        import asyncio
        import json as _json
        import app as app_module
        base = Path(self.tmp.name)
        good = Database(base / "ok.db", base / "backups")
        good.init_schema()
        orig = app_module.db
        try:
            app_module.db = good
            resp = asyncio.run(app_module.health(TestAppSecurity._request("/health")))
            self.assertEqual((resp.status_code, _json.loads(resp.body)), (200, {"status": "ok", "db": "ok"}))
            app_module.db = Database(base / "vuoto.db", base / "backups")  # nessuna tabella
            resp = asyncio.run(app_module.health(TestAppSecurity._request("/health")))
            self.assertEqual(resp.status_code, 503)
            self.assertNotIn("prodotti", resp.body.decode())
        finally:
            app_module.db = orig


class TestSalesReportAndUndo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.test_db = Database(base / "test.db", base / "backups")
        self.test_db.init_schema()
        self.repo = ProductRepository(self.test_db)

    def tearDown(self):
        self.tmp.cleanup()

    def _new(self, pim, qty=5, titolo=None, prezzo=500.0):
        return int(self.repo.create(codice_mw=pim, ean=None, titolo=titolo or f"PC {pim}", prezzo=prezzo, giacenza=qty)["id"])

    def test_sales_only_today_net_and_qualified_columns(self):
        a, b, c = self._new("300001"), self._new("300002"), self._new("300003")
        self.repo.adjust_quantity(a, -3)
        self.repo.adjust_quantity(a, 1)    # rettifica: vendute nette 2
        self.repo.adjust_quantity(b, -1)
        self.repo.adjust_quantity(b, 2)    # netto positivo: non è una vendita
        self.repo.adjust_quantity(c, -2)
        with raw_conn(self.test_db.db_path) as conn:
            # le vendite di c risalgono a due giorni fa (giornata non chiusa)
            conn.execute("UPDATE movimenti SET created_at = datetime('now', '-2 days') WHERE prodotto_id = ? AND motivo != 'creazione'", (c,))

        rows = {r["id"]: r for r in self.repo.get_today_sales_rows()}
        self.assertEqual(set(rows), {a})
        self.assertEqual(rows[a]["qty_venduta"], 2)
        self.assertEqual(rows[a]["prezzo"], 500.0)
        self.assertEqual(rows[a]["codice_mw"], "300001")
        self.assertEqual(self.repo.count_previous_days_movements(), 1)

        report = build_daily_reports(self.repo.get_today_sales_rows(), previous_days_movements=1)
        self.assertEqual(report["meta"]["movimenti_giorni_precedenti"], 1)

    def test_no_fallback_on_giacenza_base(self):
        a = self._new("300004")
        with raw_conn(self.test_db.db_path) as conn:
            conn.execute("UPDATE prodotti SET giacenza = 1 WHERE id = ?", (a,))
        self.assertEqual(self.repo.get_today_sales_rows(), [])

    def test_undo_restores_and_refuses_when_stock_changed(self):
        pid = self._new("300005", qty=0)
        _, plus = self.repo.adjust_quantity(pid, 1)
        _, minus = self.repo.adjust_quantity(pid, -1)
        with self.assertRaises(DomainError) as ctx:
            self.repo.undo_movement(plus)
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(self.repo.get_by_id(pid)["giacenza"], 0)

        row = self.repo.undo_movement(minus)
        self.assertEqual(row["giacenza"], 1)
        row = self.repo.undo_movement(plus)
        self.assertEqual(row["giacenza"], 0)

    def test_undo_creation_is_refused(self):
        pid = self._new("300006", qty=3)
        with raw_conn(self.test_db.db_path) as conn:
            mid = conn.execute("SELECT id FROM movimenti WHERE prodotto_id = ? AND motivo = 'creazione'", (pid,)).fetchone()[0]
        with self.assertRaises(DomainError):
            self.repo.undo_movement(mid)
        self.assertEqual(self.repo.get_by_id(pid)["giacenza"], 3)

    def test_swap_with_unplaced_product_keeps_occupant_exposed(self):
        a, b = self._new("300007"), self._new("300008")
        self.repo.set_posizione(b, 5, "interna", 2, "check")
        self.repo.set_posizione(a, 5, "interna", 2, "swap")
        pa, pb = self.repo.get_by_id(a), self.repo.get_by_id(b)
        self.assertEqual((pa["tavolo"], pa["lato"], pa["posizione"]), (5, "interna", 2))
        self.assertEqual((pb["tavolo"], pb["esposto"]), (None, 1))


class TestCatalogEdgeCases(unittest.TestCase):
    def meta(self, titolo, specs=None, pim="999999", ean=None):
        return extract_metadata(titolo, specs or {}, pim, ean)

    def test_ram_16gb_is_not_a_16_inch_screen(self):
        loq = self.meta("LENOVO — LOQ 83S000HNIX — LEN LOQ RYZ5 16 512 RYZ5-150 RTX3050-6 15", {"Marchio": "LENOVO"})
        self.assertEqual((loq["ram"], loq["screen"]), ("16 GB", '15"'))
        victus = self.meta("HP — Victus Gaming 15-fa2002nlx — HP 15-FA2002 I5 16 512 I5-13450HX RTX3050-6 15", {"Marchio": "HP"})
        self.assertEqual((victus["ram"], victus["screen"]), ("16 GB", '15"'))
        self.assertEqual(self.meta("Notebook 16 GB RAM 512 GB SSD")["screen"], "")
        tower = self.meta("LOQ Tower (LEN LOQ TOW I5 16 1+512 I5-14400F RTX5060-8)", {"Marchio": "LENOVO"})
        self.assertEqual((tower["ram"], tower["screen"]), ("16 GB", ""))
        aio_no_size = self.meta("IdeaCentre AIO (LEN ICAIO U5 16 512 U5-226V SH)", {"Marchio": "LENOVO"})
        self.assertEqual(aio_no_size["screen"], "")

    def test_screen_sources(self):
        self.assertEqual(self.meta("IdeaCentre AIO 27ARR9 (LEN ARR9 RYZ5 16 512 27 RYZ5-7535HS SH)", {"Marchio": "LENOVO"})["screen"], '27"')
        self.assertEqual(self.meta("ASUS — Vivobook 16 M1605 — ASUS M1605 RYZ5 16 512 RYZ5-150 SH 16", {"Marchio": "ASUS"})["screen"], '16"')
        self.assertEqual(self.meta("Idea Tab Pro Gen 2 WiFi (LEN IDEATAB PRO 8+256WF 13P 3,5K GREY)", {"Marchio": "LENOVO"})["screen"], '13"')
        self.assertEqual(self.meta("Tab TB311FU WiFi (LEN TAB 4+128 WF 10,1P FHD GREY)", {"Marchio": "LENOVO"})["screen"], '10.1"')
        self.assertEqual(self.meta('ACER — Aspire 15,6" — ACER A15 I5 8 512', {"Marchio": "ACER"})["screen"], '15.6"')
        katana = self.meta(
            "MSI — Katana 15 HX B14WFK-036IT — MSI HX B14WFK I7 16 1 I7-14650HX RTX 5060 16",
            {"Marchio": "MSI", "Modello": "Katana 15 HX B14WFK-036IT", "Sigla completa": "MSI HX B14WFK I7 16 1 I7-14650HX RTX 5060 16"},
        )
        self.assertEqual((katana["screen"], katana["ram"], katana["gpu_dedicata"]), ('15"', "16 GB", "RTX 5060"))
        self.assertEqual(self.meta("HP — OMNIBOOK 7 NGAI 14-KH0003NLX — HP 14-KH0003 RYZ7 32 1", {"Marchio": "HP"})["screen"], '14"')
        # i valori delle specifiche (es. "B.O.": "14") non vengono letti come pollici finali
        self.assertEqual(self.meta("Lenovo IdeaPad Slim 3i", {"Marchio": "LENOVO", "B.O.": "14"})["screen"], "")

    def test_tablet_memory_attached_and_6gb(self):
        plus = self.meta("Idea Tab Plus WiFi (LEN IDEATAB PLUS 8+256WF 12,1P 2,5K GREY)", {"Marchio": "LENOVO"})
        self.assertEqual((plus["ram"], plus["ssd"], plus["screen"]), ("8 GB", "256 GB", '12.1"'))
        six = self.meta("Idea Tab WiFi (LEN IDEATAB 6+128 WF 11P 2,5K GREY)", {"Marchio": "LENOVO"})
        self.assertEqual((six["ram"], six["ssd"]), ("6 GB", "128 GB"))

    def test_lenovo_slim5_target_is_strict(self):
        ip5i = self.meta("LENOVO — IdeaPad 5i 2-in-1 — LEN IP5I I5 8 512 I5-13420H SH 14", {"Marchio": "LENOVO"})
        self.assertEqual(ip5i["targets"], [])
        for title in ("LENOVO — IdeaPad Slim 5 — LEN U5 16 512", "LENOVO — IdeaPad Slim 5i 14", "LEN IPSLIM5 R7 16 1"):
            with self.subTest(title=title):
                self.assertIn("lenovo", self.meta(title, {"Marchio": "LENOVO"})["targets"])
        self.assertEqual(self.meta("Lenovo IdeaPad Slim 3i", {"Marchio": "LENOVO"})["targets"], [])

    def test_hp_bucket_matches_target(self):
        cases = {
            "HP — OmniBook 3 16-by0008nlx — HP OMNIB3 RYZ7 8 512 RYZ7-160 SH 16": ("Altri HP", []),
            "HP — OmniBook 5 Flip 14": ("OmniBook 5", ["hp"]),
            "HP — OmniBook X Flip 14": ("OmniBook X", ["hp"]),
            "HP — OMNIB7 U7 32 1": ("OmniBook 7", ["hp"]),
        }
        for title, (bucket, targets) in cases.items():
            with self.subTest(title=title):
                m = self.meta(title, {"Marchio": "HP"})
                self.assertEqual(m["hp_bucket"], bucket)
                self.assertEqual(m["targets"], targets)
        # Modello presente solo nelle specifiche: prima bucket del report e Target potevano divergere
        m = self.meta("HP 16-AF1009", {"Marchio": "HP", "Sigla completa": "HP 16-AF1009", "Processore": "OmniBook 5"})
        self.assertEqual((m["hp_bucket"], m["targets"]), ("OmniBook 5", ["hp"]))

    def test_gpu_variants(self):
        cases = {
            "ASUS TUF RYZ7 16 1 RTX5060-8 16": "RTX 5060",
            "MSI Katana RTX 4070 SUPER": "RTX 4070 SUPER",
            "MSI Vector RTX4080TI": "RTX 4080TI",
            "ASUS TUF A16 RX 7600S": "RX 7600S",
            "PC Gaming RX 7600 XT": "RX 7600 XT",
            "PC Intel ARC B580": "ARC B580",
        }
        for title, expected in cases.items():
            with self.subTest(title=title):
                self.assertEqual(self.meta(title)["gpu_dedicata"], expected)
        for title in ("Lenovo Yoga U7-258V Arc 140V", "Ryzen AI Radeon 880M", "ASUS RX-78 promo"):
            with self.subTest(title=title):
                self.assertEqual(self.meta(title)["gpu_dedicata"], "")

    def test_monitor_detection(self):
        self.assertEqual(self.meta("LENOVO — L24-4C Monitor 23,8", {"Marchio": "LENOVO"})["categoria"], "Monitor")
        self.assertEqual(self.meta("LENOVO — L27i-40", {"Marchio": "LENOVO"})["categoria"], "Monitor")
        self.assertEqual(self.meta("HP — 14-KH0003 RYZ7 32 1", {"Marchio": "HP"})["categoria"], "Computer")
        self.assertEqual(self.meta("SAMSUNG MONWLED 27 FHD")["categoria"], "Monitor")

    def test_parse_price_formats(self):
        from services.catalog import parse_price
        cases = {"1.299": 1299.0, "1.299,00": 1299.0, "699,00": 699.0, "699.00": 699.0, "12.5": 12.5,
                 "€ 1.049": 1049.0, "N/A": None, "": None, "-5": None, "2.499.000": 2499000.0}
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(parse_price(raw), expected)


class TestCsvImport(unittest.TestCase):
    HEADER = "Codice PIM;EAN;Marchio;Modello;Sigla completa;Giacenza;Prezzo EUR;Esposti\n"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.test_db = Database(base / "test.db", base / "backups")
        self.test_db.init_schema()
        self.repo = ProductRepository(self.test_db)
        self._orig_db = importer_module.db
        importer_module.db = self.test_db

    def tearDown(self):
        importer_module.db = self._orig_db
        self.tmp.cleanup()

    def _rows(self):
        with raw_conn(self.test_db.db_path) as conn:
            return conn.execute("SELECT codice_mw, titolo, giacenza, giacenza_base, prezzo FROM prodotti ORDER BY codice_mw").fetchall()

    def test_cp1252_and_header_spaces(self):
        text = " Codice PIM ;EAN ; Marchio;Modello;Sigla completa;Giacenza ;Prezzo EUR;Esposti\n"
        text += "400001;;LENOVO;IdeaPad Slim 5 – Grigio;LEN IPS5 U5 16 512;3;1.299;SI\n"
        summary = import_inventory_csv(text.encode("cp1252"))
        self.assertEqual((summary.inseriti, summary.errori), (1, 0))
        rows = self._rows()
        self.assertEqual(rows[0][0], "400001")
        self.assertIn("IdeaPad Slim 5 – Grigio", rows[0][1])
        self.assertEqual((rows[0][2], rows[0][4]), (3, 1299.0))

    def test_bad_row_is_skipped_not_the_whole_import(self):
        self.repo.create(codice_mw="400010", ean="0821844656341", titolo="Esistente A", prezzo=500.0, giacenza=1)
        self.repo.create(codice_mw="400012", ean=None, titolo="Esistente B", prezzo=600.0, giacenza=1)
        text = self.HEADER
        text += "400011;;HP;OmniBook 5;HP OMNIB5;2;700;\n"
        # PIM del prodotto B con l'EAN del prodotto A: viola l'unicità dell'EAN
        text += "400012;0821844656341;HP;OmniBook 7;HP OMNIB7;1;900;\n"
        text += "400013;;HP;OmniBook X;HP OMNIBX;4;1.099,00;\n"
        summary = import_inventory_csv(text.encode("utf-8"))
        self.assertEqual((summary.inseriti, summary.aggiornati, summary.errori), (2, 0, 1))
        self.assertIn("Riga 3", summary.dettagli_errori[0])
        self.assertIn("già usato", summary.dettagli_errori[0])
        rows = {r[0]: r for r in self._rows()}
        self.assertEqual(sorted(rows), ["400010", "400011", "400012", "400013"])
        self.assertEqual(rows["400012"][1], "Esistente B")  # riga scartata: B non è stato toccato
        self.assertEqual(rows["400013"][4], 1099.0)

    def test_same_ean_different_pim_is_reported_not_overwritten(self):
        self.repo.create(codice_mw="400040", ean="0821844656341", titolo="Originale", prezzo=500.0, giacenza=1)
        self.repo.create(codice_mw="400041", ean="0198155121869", titolo="Senza PIM", prezzo=500.0, giacenza=1)
        with raw_conn(self.test_db.db_path) as conn:
            conn.execute("UPDATE prodotti SET codice_mw = NULL WHERE codice_mw = '400041'")
        text = self.HEADER
        text += "400049;0821844656341;HP;OmniBook 5;HP OMNIB5;2;700;\n"   # EAN di 400040 con altro PIM
        text += "400042;0198155121869;HP;OmniBook 7;HP OMNIB7;3;900;\n"   # EAN di un prodotto senza PIM: lo completa
        summary = import_inventory_csv(text.encode("utf-8"))
        self.assertEqual((summary.aggiornati, summary.errori), (1, 1))
        self.assertIn("EAN già associato al PIM 400040", summary.dettagli_errori[0])
        rows = {r[0]: r for r in self._rows()}
        self.assertEqual(rows["400040"][1], "Originale")
        self.assertNotIn("400049", rows)
        self.assertEqual(rows["400042"][2], 3)

    def test_update_keeps_today_delta(self):
        pid = int(self.repo.create(codice_mw="400020", ean=None, titolo="PC", prezzo=500.0, giacenza=5)["id"])
        self.repo.adjust_quantity(pid, -2)  # oggi: giacenza 3, base 5, delta -2
        summary = import_inventory_csv((self.HEADER + "400020;;ACER;Aspire;ACER A15;10;;\n").encode("utf-8"))
        self.assertEqual(summary.aggiornati, 1)
        codice, _titolo, giacenza, base, prezzo = self._rows()[0]
        self.assertEqual((giacenza, base, giacenza - base), (10, 12, -2))
        self.assertEqual(prezzo, 500.0)  # prezzo vuoto nel CSV: resta quello esistente

    def test_import_is_atomic_on_unexpected_errors(self):
        text = self.HEADER + "400030;;ACER;Aspire;A;1;;\n400031;;ACER;Swift;B;1;;\n"
        original = importer_module._import_row
        calls = {"n": 0}

        def flaky(conn, row):
            calls["n"] += 1
            if calls["n"] == 2:
                raise sqlite3.OperationalError("disco pieno")
            return original(conn, row)

        importer_module._import_row = flaky
        try:
            with self.assertRaises(sqlite3.OperationalError):
                import_inventory_csv(text.encode("utf-8"))
        finally:
            importer_module._import_row = original
        self.assertEqual(self._rows(), [])

    def test_too_large_file_is_rejected(self):
        with self.assertRaises(DomainError) as ctx:
            import_inventory_csv(b"x" * (importer_module.MAX_CSV_BYTES + 1))
        self.assertEqual(ctx.exception.status_code, 413)


if __name__ == "__main__":
    unittest.main()
