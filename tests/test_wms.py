from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from database import Database, DomainError, ProductRepository
from services.catalog import extract_metadata, is_valid_gtin_checksum, normalize_ean
from services.csv_importer import import_mediaworld_csv
from services.reports import build_daily_reports
import database as db_module
import services.csv_importer as importer_module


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


if __name__ == "__main__":
    unittest.main()
