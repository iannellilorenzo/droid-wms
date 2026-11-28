from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from database import Database, DomainError, ProductRepository
from services.catalog import extract_metadata, is_valid_gtin_checksum, normalize_ean
from services.csv_importer import import_mediaworld_csv
import database as db_module
import services.csv_importer as importer_module


class TestCatalogAndTargets(unittest.TestCase):
    def test_gtin_checksum_validation(self):
        self.assertTrue(is_valid_gtin_checksum("0199276800732"))
        self.assertTrue(is_valid_gtin_checksum("198155121869"))
        self.assertFalse(is_valid_gtin_checksum("0199276800739"))
        self.assertEqual(normalize_ean("198155121869", enforce_checksum=True), "0198155121869")
        self.assertIsNone(normalize_ean("198155121860", enforce_checksum=True))

    def test_target_classification_rules(self):
        yoga = extract_metadata("LENOVO — Yoga Slim 7", {"Marchio": "LENOVO"}, "766508", None)
        self.assertIn("lenovo", yoga["targets"])
        self.assertNotIn("intel", yoga["targets"])  # Ryzen 330 non deve scattare come Intel 3a

        slim3_intel3 = extract_metadata(
            "LENOVO — IdeaPad Slim 3i — LEN IPSLIM3I C5 16 512 C5-320 SH 14",
            {"Marchio": "LENOVO"},
            "764983",
            None,
        )
        self.assertIn("intel", slim3_intel3["targets"])
        self.assertNotIn("lenovo", slim3_intel3["targets"])

        hp_omni = extract_metadata("HP — OmniBook Ultra 14", {"Marchio": "HP"}, "999001", None)
        self.assertEqual(hp_omni["targets"], ["hp"])

        yoga_tab = extract_metadata("LENOVO — Yoga Tab WiFi", {"Marchio": "LENOVO"}, "548160", "198158756044")
        self.assertEqual(yoga_tab["targets"], ["lenovo"])


class TestRepositoryAndLedger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.test_db = Database(base / "test.db", base / "backups")
        self.test_db.init_schema()
        self.repo = ProductRepository(self.test_db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_legacy_schema_without_created_at(self):
        import sqlite3
        legacy_path = Path(self.tmp.name) / "legacy.db"
        conn = sqlite3.connect(str(legacy_path))
        conn.execute("CREATE TABLE prodotti (id INTEGER PRIMARY KEY, codice_mw TEXT, ean TEXT, titolo TEXT NOT NULL, prezzo REAL, giacenza INTEGER DEFAULT 0)")
        conn.execute("INSERT INTO prodotti (codice_mw, titolo, prezzo, giacenza) VALUES ('123456', 'Legacy PC', 499.0, 2)")
        conn.commit()
        conn.close()

        migrated_db = Database(legacy_path, Path(self.tmp.name) / "bkp")
        migrated_db.init_schema()
        repo = ProductRepository(migrated_db)
        rows = repo.list_all()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["titolo"], "Legacy PC")

    def test_quantity_ledger_and_undo(self):
        created = self.repo.create(
            codice_mw="595191",
            ean="0199276248008",
            titolo="LENOVO — Idea Tab WiFi",
            prezzo=249.99,
            giacenza=5,
        )
        pid = int(created["id"])

        updated, mov_id = self.repo.adjust_quantity(pid, -2)
        self.assertEqual(updated["giacenza"], 3)
        self.assertIsNotNone(mov_id)

        restored = self.repo.undo_movement(int(mov_id))
        self.assertEqual(restored["giacenza"], 5)

    def test_duplicate_ean_raises_conflict(self):
        self.repo.create(codice_mw="111111", ean="0199276800732", titolo="Item A", prezzo=None, giacenza=1)
        with self.assertRaises(DomainError) as ctx:
            self.repo.create(codice_mw="222222", ean="0199276800732", titolo="Item B", prezzo=None, giacenza=1)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_csv_import_idempotent_preserves_price_and_esposto(self):
        orig_db = db_module.db
        orig_imp_db = importer_module.db
        try:
            db_module.db = self.test_db
            importer_module.db = self.test_db

            p = self.repo.create(
                codice_mw="764983",
                ean="0828143017934",
                titolo="LENOVO — IdeaPad Slim 3i",
                prezzo=599.0,
                giacenza=4,
            )
            self.repo.set_esposto(int(p["id"]), True)

            csv_data = (
                "Codice PIM,EAN,Stato,Marchio,Modello,Sigla completa,Giacenza,B.O.,Esposti\n"
                "764983,0828143017934,PREZZO BLOCCATO,LENOVO,IdeaPad Slim 3i,LEN 15IPH11 C5 16 512 C5-320 SH 14,12,0,\n"
                "596052,0199276718594,PREZZO BLOCCATO,LENOVO,LOQ Essential,LEN LOQESS I7 16 512 I7-13650HX RTX5050-8 15,3,0,\n"
            ).encode("utf-8")

            summary = import_mediaworld_csv(csv_data)
            self.assertEqual(summary.aggiornati, 1)
            self.assertEqual(summary.inseriti, 1)

            reloaded = self.repo.get_by_id(int(p["id"]))
            self.assertEqual(reloaded["giacenza"], 12)
            self.assertEqual(float(reloaded["prezzo"]), 599.0)
            self.assertEqual(int(reloaded["esposto"]), 1)
        finally:
            db_module.db = orig_db
            importer_module.db = orig_imp_db


if __name__ == "__main__":
    unittest.main()
