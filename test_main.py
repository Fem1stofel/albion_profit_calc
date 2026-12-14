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
from albion_profit.materials import (
    is_resource_or_material,
    list_resource_material_ids,
    prioritize_materials,
)
from albion_profit.refine import (
    ceil_lower_needed,
    get_tree,
    lower_cloth_id,
    lower_refined_id,
    output_count,
    recipes_for,
    refine_profit,
    return_rate_percent,
    station_fee,
)
from albion_profit.scan import _persist_chunk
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

    def test_refine_cloth_endpoint(self):
        response = self.client.get("/api/refine/cloth", params={
            "fiber_city": 4,
            "sell_city": 7,
            "station_fee": 500,
        })
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["rrr_no_focus"], 36.7)
        self.assertEqual(data["rrr_focus"], 53.9)
        self.assertEqual(data["refine_city"], "Lymhurst")
        self.assertEqual(data["tree"], "cloth")
        self.assertEqual(len(data["rows"]), 27)
        self.assertEqual(data["rows"][0]["item_id"], "T2_CLOTH")
        enchanted = next(row for row in data["rows"] if row["label"] == "T4.1")
        self.assertEqual(enchanted["lower_item_id"], "T3_CLOTH")
        self.assertEqual(enchanted["raw_item_id"], "T4_FIBER_LEVEL1@1")

    def test_refine_stone_endpoint(self):
        response = self.client.get("/api/refine/stone", params={
            "raw_city": 7,
            "sell_city": 6,
            "station_fee": 200,
        })
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["tree"], "stone")
        self.assertEqual(data["refine_city"], "Bridgewatch")
        self.assertTrue(data["is_stone"])
        self.assertEqual(data["max_enchant"], 3)
        self.assertEqual(len(data["rows"]), 22)
        row = next(r for r in data["rows"] if r["label"] == "T5.2")
        self.assertEqual(row["output_count"], 4)
        self.assertEqual(row["lower_count"], 4)
        self.assertEqual(row["item_id"], "T5_STONEBLOCK")
        self.assertEqual(row["raw_item_id"], "T5_ROCK_LEVEL2@2")
        self.assertEqual(row["lower_item_id"], "T4_STONEBLOCK")

    def test_refine_trees_endpoint(self):
        response = self.client.get("/api/refine/trees")
        self.assertEqual(response.status_code, 200)
        keys = [t["key"] for t in response.json()["trees"]]
        self.assertEqual(keys, ["cloth", "planks", "metalbar", "leather", "stone"])

    def test_items_catalog_endpoint(self):
        response = self.client.get("/api/items-catalog", params={"q": "bag", "limit": 10})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("items", data)
        self.assertLessEqual(len(data["items"]), 10)


class TestMaterialsScan(unittest.TestCase):
    def test_resource_ids_cover_raw_and_refined(self):
        ids = list_resource_material_ids()
        self.assertGreaterEqual(len(ids), 200)
        self.assertTrue(any(i.startswith("T4_FIBER") for i in ids))
        self.assertTrue(any(i.startswith("T4_CLOTH") for i in ids))
        self.assertTrue(any(i.startswith("T5_ORE") for i in ids))
        self.assertTrue(any(i.startswith("T5_METALBAR") for i in ids))
        self.assertFalse(any("ARMOR" in i for i in ids))
        self.assertTrue(is_resource_or_material("T8_CLOTH_LEVEL4@4"))
        self.assertFalse(is_resource_or_material("T4_BAG"))

    def test_materials_come_first_in_scan_order(self):
        ordered = prioritize_materials(["T4_BAG", "T2_FIBER", "T8_SWORD"])
        self.assertEqual(ordered[0], "T1_HIDE")
        self.assertLess(ordered.index("T2_FIBER"), ordered.index("T4_BAG"))
        self.assertGreater(ordered.index("T4_BAG"), ordered.index("T8_CLOTH"))
        self.assertEqual(ordered[-2:], ["T4_BAG", "T8_SWORD"])

    def test_persist_single_city_material_without_route_profit(self):
        """One city + no arb opportunity must still land in market_orders."""
        from albion_profit.db import get_connection, put_connection

        item_id = "T9_TEST_FIBER_SCAN"
        grouped = {
            item_id: [
                {
                    "city": "Lymhurst",
                    "sell_price_min": 123,
                    "buy_price_max": 100,
                    "sell_volume": 5,
                    "buy_volume": 2,
                }
            ]
        }
        multi = _persist_chunk([item_id], grouped)
        self.assertEqual(multi, 0)

        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT order_type, price FROM albion.market_orders
                WHERE item_id = %s ORDER BY order_type
                """,
                (item_id,),
            )
            rows = cur.fetchall()
            self.assertEqual(rows, [("buy", 100), ("sell", 123)])
            cur.execute("DELETE FROM albion.market_orders WHERE item_id = %s", (item_id,))
            cur.execute("DELETE FROM albion.items WHERE item_id = %s", (item_id,))
            conn.commit()
            cur.close()
        finally:
            put_connection(conn)


class TestClothRefine(unittest.TestCase):
    def test_return_rates(self):
        self.assertEqual(return_rate_percent(False), 36.7)
        self.assertEqual(return_rate_percent(True), 53.9)

    def test_station_fee(self):
        self.assertEqual(station_fee(2, 0, 500), 0)
        self.assertEqual(station_fee(4, 0, 500), 9)
        self.assertEqual(station_fee(4, 1, 500), 18)
        self.assertEqual(station_fee(4, 0, 0), 0)

    def test_lower_cloth_rules(self):
        self.assertIsNone(lower_cloth_id(2, 0))
        self.assertEqual(lower_cloth_id(4, 2), "T3_CLOTH")
        self.assertEqual(lower_cloth_id(5, 2), "T4_CLOTH_LEVEL2@2")

    def test_profit_on_fixed_prices(self):
        result = refine_profit(
            fiber_price=100,
            fiber_count=2,
            lower_price=50,
            needs_lower=True,
            sell_price=400,
            tier=4,
            enchant=0,
            usage_fee=500,
            use_focus=False,
        )
        self.assertIsNotNone(result)
        self.assertEqual(result["station_fee"], 9)
        self.assertGreater(result["profit"], 0)
        self.assertGreater(result["roi"], 0)

    def test_missing_price(self):
        self.assertIsNone(refine_profit(
            fiber_price=None,
            fiber_count=1,
            lower_price=None,
            needs_lower=False,
            sell_price=100,
            tier=2,
            enchant=0,
            usage_fee=0,
            use_focus=False,
        ))

    def test_all_trees_recipe_counts(self):
        self.assertEqual(len(recipes_for("cloth")), 27)
        self.assertEqual(len(recipes_for("planks")), 27)
        self.assertEqual(len(recipes_for("metalbar")), 27)
        self.assertEqual(len(recipes_for("leather")), 27)
        self.assertEqual(len(recipes_for("stone")), 22)

    def test_stone_output_and_lower(self):
        stone = get_tree("stone")
        self.assertEqual(output_count(stone, 0), 1)
        self.assertEqual(output_count(stone, 1), 2)
        self.assertEqual(output_count(stone, 2), 4)
        self.assertEqual(output_count(stone, 3), 8)
        self.assertEqual(lower_refined_id(stone, 5, 2), "T4_STONEBLOCK")
        self.assertEqual(lower_refined_id(get_tree("planks"), 5, 2), "T4_PLANKS_LEVEL2@2")

    def test_stone_profit_multi_output(self):
        # 3 rock @100 + 4 lower blocks @50 → materials before RRR = 500
        # no focus RRR 36.7% → material_cost ≈ 316.5
        # sell 200 × 4 blocks, tax 6.5% → revenue ≈ 748
        result = refine_profit(
            raw_price=100,
            raw_count=3,
            lower_price=50,
            lower_count=4,
            sell_price=200,
            output_count=4,
            tier=5,
            enchant=2,
            usage_fee=0,
            use_focus=False,
        )
        self.assertIsNotNone(result)
        self.assertEqual(result["output_count"], 4)
        self.assertEqual(result["revenue"], 748)
        self.assertGreater(result["profit"], 0)

    def test_ceil_lower_needed(self):
        # T7 stone .0: 5 raw + 1 block → ceil(2546/5) = 510
        self.assertEqual(ceil_lower_needed(2546, 5, 1), 510)
        # T7 stone .2: 5 raw + 4 blocks → ceil(2546*4/5) = 2037
        self.assertEqual(ceil_lower_needed(2546, 5, 4), 2037)
        self.assertIsNone(ceil_lower_needed(2546, 5, 0))
        self.assertIsNone(ceil_lower_needed(0, 5, 1))
        self.assertEqual(ceil_lower_needed(1, 5, 1), 1)


class TestDatabaseInit(unittest.TestCase):
    def test_database_init_module(self):
        from init_db import init_database

        init_database(auto_create=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
