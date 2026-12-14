"""
Unit and Integration Tests for Albion Profit Calculator
=======================================================
Запуск: pytest test_main.py -v
"""

import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from main import (
    ALBION_LOCATIONS,
    CITY_MAP,
    app,
    build_icon_url,
    calculate_profit,
    get_item_meta,
    load_items_catalog,
)
from albion_profit.albion_client import chunk_item_ids
from fastapi.testclient import TestClient


class TestCalculateProfit(unittest.TestCase):
    def test_basic_profit_calculation(self):
        result = calculate_profit(1000, 1500, tax_rate=6.5)
        self.assertEqual(result["gross_profit"], 500)
        self.assertEqual(result["tax"], 97)
        self.assertEqual(result["net_profit"], 402)
        self.assertAlmostEqual(result["roi_percent"], 40.25, places=0)

    def test_no_profit_scenario(self):
        result = calculate_profit(1000, 1000, tax_rate=6.5)
        self.assertEqual(result["gross_profit"], 0)
        self.assertEqual(result["net_profit"], -65)
        self.assertLess(result["roi_percent"], 0)

    def test_loss_scenario(self):
        result = calculate_profit(1500, 1000, tax_rate=6.5)
        self.assertEqual(result["gross_profit"], -500)
        self.assertLess(result["net_profit"], -500)

    def test_zero_buy_price(self):
        result = calculate_profit(0, 100, tax_rate=6.5)
        self.assertEqual(result["roi_percent"], 0)

    def test_custom_tax_rate(self):
        result = calculate_profit(1000, 1100, tax_rate=3.0)
        expected_net = (1100 * 0.97) - 1000
        self.assertAlmostEqual(result["net_profit"], expected_net, places=0)

    def test_zero_tax_rate(self):
        result = calculate_profit(1000, 1500, tax_rate=0)
        self.assertEqual(result["tax"], 0)
        self.assertEqual(result["net_profit"], 500)

    def test_high_tax_rate(self):
        result = calculate_profit(1000, 1100, tax_rate=20.0)
        self.assertEqual(result["tax"], 220)
        self.assertLess(result["net_profit"], 0)

    def test_large_numbers(self):
        result = calculate_profit(1000000, 1500000, tax_rate=6.5)
        self.assertEqual(result["gross_profit"], 500000)
        self.assertAlmostEqual(result["roi_percent"], 40.25, places=0)

    def test_return_types(self):
        result = calculate_profit(1000, 1500)
        self.assertIsInstance(result, dict)
        self.assertIsInstance(result["gross_profit"], int)
        self.assertIsInstance(result["tax"], int)
        self.assertIsInstance(result["net_profit"], int)
        self.assertIsInstance(result["roi_percent"], float)


class TestBuildIconUrl(unittest.TestCase):
    def test_basic_icon_url(self):
        url = build_icon_url("T4_ARMOR_CLOTH")
        self.assertIn("render.albiononline.com", url)
        self.assertIn("T4_ARMOR_CLOTH", url)
        self.assertIn("size=64", url)

    def test_url_format(self):
        self.assertEqual(
            build_icon_url("T4_BAG"),
            "https://render.albiononline.com/v1/item/T4_BAG.png?size=64",
        )


class TestCityMap(unittest.TestCase):
    def test_all_locations_in_map(self):
        for city in ALBION_LOCATIONS.split(","):
            self.assertIn(city, CITY_MAP)

    def test_unique_city_ids(self):
        ids = list(CITY_MAP.values())
        self.assertEqual(len(ids), len(set(ids)))


class TestGetItemMeta(unittest.TestCase):
    @patch("albion_profit.catalog.load_items_catalog")
    def test_existing_item(self, mock_load):
        mock_load.return_value = {
            "T4_BAG": {
                "name_ru": "Сумка адепта",
                "name_en": "Journeyman's Bag",
                "icon_url": "https://example.com/icon.png",
            }
        }
        meta = get_item_meta("T4_BAG")
        self.assertEqual(meta["name_ru"], "Сумка адепта")
        self.assertEqual(meta["name_en"], "Journeyman's Bag")

    @patch("albion_profit.catalog.load_items_catalog")
    def test_nonexistent_item_fallback(self, mock_load):
        mock_load.return_value = {}
        meta = get_item_meta("UNKNOWN_ITEM")
        self.assertEqual(meta["name_ru"], "UNKNOWN_ITEM")
        self.assertIn("icon_url", meta)


class TestLoadItemsCatalog(unittest.TestCase):
    def test_catalog_from_gzip(self):
        load_items_catalog.cache_clear()
        catalog = load_items_catalog()
        self.assertIsInstance(catalog, dict)
        self.assertGreater(len(catalog), 1000)
        sample_id = next(iter(catalog))
        self.assertIn("name_ru", catalog[sample_id])
        self.assertIn("icon_url", catalog[sample_id])


class TestChunkItemIds(unittest.TestCase):
    def test_respects_max_ids(self):
        ids = [f"ITEM_{i}" for i in range(250)]
        chunks = chunk_item_ids(
            ids,
            max_ids=80,
            max_url_len=3800,
            base_url="https://example.com/api/v2/stats/prices",
            locations="A,B,C",
        )
        self.assertTrue(all(len(c) <= 80 for c in chunks))
        self.assertEqual(sum(len(c) for c in chunks), 250)


class TestEdgeCases(unittest.TestCase):
    def test_negative_prices(self):
        self.assertIsInstance(calculate_profit(-1000, 500, tax_rate=6.5), dict)

    def test_float_inputs(self):
        result = calculate_profit(1000.5, 1500.7, tax_rate=6.5)
        self.assertIsInstance(result["gross_profit"], int)


class TestApiEndpoints(unittest.TestCase):
    def setUp(self):
        self._cm = TestClient(app)
        self.client = self._cm.__enter__()

    def tearDown(self):
        self._cm.__exit__(None, None, None)

    def test_root_endpoint(self):
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_docs_endpoint(self):
        self.assertEqual(self.client.get("/docs").status_code, 200)

    def test_health_endpoint(self):
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json().get("status"), "ok")

    def test_locations_endpoint(self):
        response = self.client.get("/api/locations")
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()["locations"]), 0)

    def test_scan_progress_endpoint(self):
        response = self.client.get("/api/scan-progress")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("running", data)
        self.assertIn("processed", data)

    def test_items_catalog_endpoint(self):
        response = self.client.get("/api/items-catalog", params={"q": "bag", "limit": 10})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("items", data)
        self.assertLessEqual(len(data["items"]), 10)


class TestDatabaseInit(unittest.TestCase):
    def test_database_init_module(self):
        from init_db import init_database

        init_database(auto_create=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
