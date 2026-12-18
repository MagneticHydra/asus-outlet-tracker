import unittest
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup

from product_details import map_specs, pairs_from_page
from discord_notifier import (
    apply_events_to_state,
    card_targets,
    current_status,
    edit_card,
    make_product_embed,
)


class ProductDetailsTests(unittest.TestCase):
    def test_extracts_technical_specs_from_rows(self):
        soup = BeautifulSoup("""
        <table>
          <tr><th>Processor</th><td>Intel Core i9-12900H</td></tr>
          <tr><th>Graphics Card</th><td>NVIDIA GeForce RTX 3060 6GB</td></tr>
          <tr><th>Memory</th><td>32GB LPDDR5</td></tr>
          <tr><th>Storage</th><td>1TB M.2 NVMe SSD</td></tr>
          <tr><th>Display</th><td>15.6 inch 4K OLED</td></tr>
        </table>
        """, "html.parser")
        specs = map_specs(pairs_from_page(soup))
        self.assertEqual(specs["cpu"], "Intel Core i9-12900H")
        self.assertEqual(specs["gpu"], "NVIDIA GeForce RTX 3060 6GB")
        self.assertEqual(specs["ram"], "32GB LPDDR5")
        self.assertEqual(specs["storage"], "1TB M.2 NVMe SSD")
        self.assertEqual(specs["display"], "15.6 inch 4K OLED")


class PersistentCardTests(unittest.TestCase):
    def setUp(self):
        self.product = {
            "part_number": "90NB-TEST-RF",
            "name": "ASUS Vivobook Test",
            "url": "https://in.store.asus.com/test-product.html",
            "image_url": "https://dlcdnwebimgs.asus.com/test-product.jpg",
            "price_inr": 50000,
            "original_price_inr": 65000,
            "availability": "available",
            "category": "vivobook",
            "condition": "ASUS refurbished",
            "specs": {
                "cpu": "Snapdragon X Plus",
                "gpu": "Qualcomm Adreno",
                "ram": "16GB LPDDR5X",
                "storage": "512GB PCIe SSD",
                "display": "14 inch FHD+",
            },
        }
        self.now = "2026-12-18T10:15:00+00:00"

    def test_restock_duration_is_calculated(self):
        state = {
            "availability": "sold_out_or_notify",
            "status_changed_at": "2026-12-18T10:00:00+00:00",
            "unavailable_since": "2026-12-18T10:00:00+00:00",
            "available_since": None,
            "first_seen_at": "2026-12-17T10:00:00+00:00",
        }
        event = {
            "type": "restock",
            "product_key": "90NB-TEST-RF",
            "checked_at": self.now,
        }
        updated = apply_events_to_state(state, self.product, [event], self.now)
        self.assertEqual(updated["restocked_after_seconds"], 900)
        self.assertEqual(updated["last_transition"], "restock")

    def test_recently_removed_uses_yellow_state(self):
        product = dict(self.product, availability="sold_out_or_notify")
        state = {
            "availability": "sold_out_or_notify",
            "unavailable_since": "2026-12-18T10:00:00+00:00",
        }
        label, color = current_status(product, state, self.now)
        self.assertIn("Recently Removed", label)
        self.assertEqual(color, 0xF1C40F)

    def test_long_unavailability_uses_red_state(self):
        product = dict(self.product, availability="sold_out_or_notify")
        state = {
            "availability": "sold_out_or_notify",
            "unavailable_since": "2026-12-16T10:00:00+00:00",
        }
        label, color = current_status(product, state, self.now)
        self.assertIn("Temporarily Unavailable", label)
        self.assertEqual(color, 0xE74C3C)

    def test_rich_embed_contains_price_specs_code_and_image(self):
        state = {
            "availability": "available",
            "first_seen_at": "2026-12-18T10:00:00+00:00",
            "last_transition": "baseline",
        }
        embed = make_product_embed(self.product, state, self.now)
        self.assertEqual(embed["thumbnail"]["url"], self.product["image_url"])
        self.assertIn("₹50,000", str(embed["fields"]))
        self.assertIn("90NB-TEST-RF", str(embed["fields"]))
        self.assertIn("Snapdragon X Plus", str(embed["fields"]))
        self.assertIn("512GB PCIe SSD", str(embed["fields"]))
        self.assertEqual(embed["color"], 0x2ECC71)

    def test_card_targets_include_category_and_master_channel(self):
        hooks = {
            "DISCORD_WEBHOOK_VIVOBOOK": "https://discord.com/api/webhooks/111/abc",
            "DISCORD_WEBHOOK_NEW_LISTINGS_RESTOCKS": "https://discord.com/api/webhooks/222/def",
        }
        targets = card_targets(self.product, hooks)
        self.assertEqual(
            targets,
            [
                ("category_vivobook", hooks["DISCORD_WEBHOOK_VIVOBOOK"]),
                ("master_listings", hooks["DISCORD_WEBHOOK_NEW_LISTINGS_RESTOCKS"]),
            ],
        )

    @patch("discord_notifier.time.sleep")
    @patch("discord_notifier.requests.patch")
    def test_existing_card_uses_discord_edit_endpoint(self, mock_patch, _mock_sleep):
        response = Mock()
        response.status_code = 200
        response.raise_for_status.return_value = None
        mock_patch.return_value = response

        webhook = "https://discord.com/api/webhooks/123/token"
        self.assertTrue(edit_card(webhook, "987654321", {"title": "Updated"}))
        mock_patch.assert_called_once()
        self.assertEqual(
            mock_patch.call_args.args[0],
            webhook + "/messages/987654321",
        )


if __name__ == "__main__":
    unittest.main()
