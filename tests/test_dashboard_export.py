import unittest

from discord_notifier import build_price_leaderboard_data


class DashboardExportTests(unittest.TestCase):
    def test_export_includes_dated_price_history_and_recorded_extremes(self):
        products = [{
            "part_number": "TEST-RF",
            "name": "ASUS Test Vivobook",
            "category": "vivobook",
            "availability": "available",
            "price_inr": 42000,
            "original_price_inr": 50000,
            "url": "https://in.store.asus.com/test-product.html",
        }]
        history = {
            "products": {
                "TEST-RF": {
                    "lowest_price_inr": 40000,
                    "highest_price_inr": 45000,
                    "observations": [
                        {"checked_at": "2026-12-16T10:00:00+00:00", "price_inr": 45000},
                        {"checked_at": "2026-12-17T10:00:00+00:00", "price_inr": 40000},
                    ],
                }
            }
        }

        result = build_price_leaderboard_data(
            products, history, "2026-12-18T10:00:00+00:00"
        )
        item = result["products"][0]

        self.assertEqual(item["price_history_points"], [
            {"checked_at": "2026-12-16T10:00:00+00:00", "price_inr": 45000},
            {"checked_at": "2026-12-17T10:00:00+00:00", "price_inr": 40000},
        ])
        self.assertEqual(item["highest_recorded_price_inr"], 45000)
        self.assertEqual(item["recorded_low_inr"], 40000)
        self.assertEqual(result["at_or_below_recorded_low_count"], 1)

    def test_export_omits_malformed_history_points(self):
        products = [{
            "part_number": "TEST-RF",
            "name": "ASUS Test",
            "availability": "available",
            "price_inr": 42000,
            "url": "https://in.store.asus.com/test-product.html",
        }]
        history = {
            "products": {
                "TEST-RF": {
                    "observations": [
                        {"checked_at": "2026-12-16T10:00:00+00:00", "price_inr": 43000},
                        {"checked_at": None, "price_inr": 41000},
                        {"checked_at": "2026-12-17T10:00:00+00:00", "price_inr": "bad"},
                    ]
                }
            }
        }

        result = build_price_leaderboard_data(
            products, history, "2026-12-18T10:00:00+00:00"
        )
        self.assertEqual(result["products"][0]["price_history_points"], [
            {"checked_at": "2026-12-16T10:00:00+00:00", "price_inr": 43000}
        ])


if __name__ == "__main__":
    unittest.main()
