import unittest

from discord_legacy_cleanup import (
    canonical_product_cards_payload,
    cleanup_endpoint,
    webhook_payload,
)


class LegacyDiscordCleanupConfigTests(unittest.TestCase):
    def test_cleanup_endpoint_reuses_worker_origin(self):
        self.assertEqual(
            cleanup_endpoint("https://tracker.example.workers.dev/watch-events"),
            "https://tracker.example.workers.dev/cleanup-legacy-events",
        )

    def test_cleanup_endpoint_rejects_non_worker_or_wrong_path(self):
        with self.assertRaises(ValueError):
            cleanup_endpoint("http://tracker.example.workers.dev/watch-events")
        with self.assertRaises(ValueError):
            cleanup_endpoint("https://tracker.example.workers.dev/discord")

    def test_payload_includes_all_legacy_event_hooks_and_configured_categories(self):
        env = {
            "DISCORD_WEBHOOK_NEW_LISTINGS_RESTOCKS": "https://discord.com/api/webhooks/1/a",
            "DISCORD_WEBHOOK_PRICE_DROPS": "https://discord.com/api/webhooks/2/b",
            "DISCORD_WEBHOOK_PRICE_HIKES": "https://discord.com/api/webhooks/3/c",
            "DISCORD_WEBHOOK_UNAVAILABLE": "https://discord.com/api/webhooks/4/d",
            "DISCORD_WEBHOOK_VIVOBOOK": "https://discord.com/api/webhooks/5/e",
        }
        payload = webhook_payload(env)
        self.assertEqual(payload["new_listings_restocks"], env["DISCORD_WEBHOOK_NEW_LISTINGS_RESTOCKS"])
        self.assertEqual(payload["price_drops"], env["DISCORD_WEBHOOK_PRICE_DROPS"])
        self.assertEqual(payload["price_hikes"], env["DISCORD_WEBHOOK_PRICE_HIKES"])
        self.assertEqual(payload["unavailable"], env["DISCORD_WEBHOOK_UNAVAILABLE"])
        self.assertEqual(payload["vivobook"], env["DISCORD_WEBHOOK_VIVOBOOK"])
        self.assertNotIn("zenbook", payload)

    def test_payload_refuses_to_mark_migration_ready_without_legacy_event_hooks(self):
        with self.assertRaisesRegex(ValueError, "Legacy event webhook secrets are missing"):
            webhook_payload({
                "DISCORD_WEBHOOK_NEW_LISTINGS_RESTOCKS": "https://discord.com/api/webhooks/1/a",
            })


if __name__ == "__main__":
    unittest.main()


class CanonicalProductCardPayloadTests(unittest.TestCase):
    def test_payload_keeps_only_one_unambiguous_category_card_per_part_number(self):
        store = {
            "products": {
                "90NB-ONE-RF": {
                    "messages": {
                        "category_vivobook": {"message_id": "1583387705574821982"},
                        "master_listings": {"message_id": "1583387705574821983"},
                    }
                },
                "90NB-MULTI-RF": {
                    "messages": {
                        "category_vivobook": {"message_id": "1583387705574821984"},
                        "category_zenbook": {"message_id": "1583387705574821985"},
                    }
                },
                "90NB-NONE-RF": {"messages": {}},
            }
        }
        self.assertEqual(
            canonical_product_cards_payload(store),
            {"90NB-ONE-RF": "1583387705574821982"},
        )
