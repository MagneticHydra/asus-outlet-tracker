import unittest
from unittest.mock import Mock, patch

from discord_legacy_cleanup import (
    canonical_product_cards_payload,
    cleanup_endpoint,
    webhook_payload,
    run_cleanup_until_complete,
    verify_worker_version,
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

    @patch("discord_legacy_cleanup.requests.get")
    def test_worker_version_check_accepts_expected_cleanup_feature(self, get):
        response = Mock()
        response.ok = True
        response.json.return_value = {
            "ok": True,
            "features": {
                "legacy_card_cleanup": "one-time-event-alert-and-duplicate-card-scan-v5"
            },
        }
        get.return_value = response

        result = verify_worker_version({
            "WATCH_EVENTS_URL": "https://asus-outlet-tracker-scheduler.magnetichydra59.workers.dev/watch-events"
        })

        self.assertEqual(result, "one-time-event-alert-and-duplicate-card-scan-v5")
        get.assert_called_once_with(
            "https://asus-outlet-tracker-scheduler.magnetichydra59.workers.dev/health",
            timeout=20,
        )

    @patch("discord_legacy_cleanup.requests.get")
    def test_worker_version_check_rejects_stale_or_wrong_worker(self, get):
        response = Mock()
        response.ok = True
        response.json.return_value = {
            "ok": True,
            "features": {"legacy_card_cleanup": "one-time-duplicate-card-scan-v3"},
        }
        get.return_value = response

        with self.assertRaisesRegex(RuntimeError, "stale or points to the wrong Worker"):
            verify_worker_version({
                "WATCH_EVENTS_URL": "https://old-worker.example.workers.dev/watch-events"
            })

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



class LegacyDiscordCleanupLoopTests(unittest.TestCase):
    def test_until_complete_repeats_batches_until_worker_reports_complete(self):
        with patch(
            "discord_legacy_cleanup.run_cleanup",
            side_effect=[
                {"complete": False, "total_scanned": 173},
                {"complete": True, "total_scanned": 296, "total_duplicate_cards_deleted": 2},
            ],
        ) as run, patch("discord_legacy_cleanup.time.sleep") as sleep:
            result = run_cleanup_until_complete(max_requests=3, delay_seconds=1)

        self.assertTrue(result["complete"])
        self.assertEqual(run.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_until_complete_stops_immediately_when_migration_is_already_complete(self):
        with patch(
            "discord_legacy_cleanup.run_cleanup",
            return_value={"complete": True, "already_complete": True},
        ) as run, patch("discord_legacy_cleanup.time.sleep") as sleep:
            result = run_cleanup_until_complete(max_requests=3)

        self.assertTrue(result["already_complete"])
        run.assert_called_once()
        sleep.assert_not_called()

    def test_until_complete_has_a_bound_and_preserves_saved_progress(self):
        with patch(
            "discord_legacy_cleanup.run_cleanup",
            return_value={"complete": False, "total_scanned": 173},
        ) as run, patch("discord_legacy_cleanup.time.sleep"):
            with self.assertRaisesRegex(RuntimeError, "rerun the One-time Discord cleanup workflow"):
                run_cleanup_until_complete(max_requests=2, delay_seconds=0)

        self.assertEqual(run.call_count, 2)
