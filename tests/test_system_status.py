import unittest

from system_status import build_system_status


class SystemStatusTests(unittest.TestCase):
    def test_successful_run_updates_scrape_and_catalogue_summary(self):
        status = build_system_status(
            {},
            {
                "checked_at": "2026-12-24T12:00:00+00:00",
                "product_count": 24,
                "tracked_product_count": 43,
                "event_count": 3,
                "url_check_stats": {"checked": 8, "reachable": 5, "unknown": 2, "ghost_suspected": 1},
                "parser_note": "HTML card extraction",
            },
            {
                "generated_at": "2026-12-24T12:00:00+00:00",
                "available_priced_count": 22,
                "archive_count": 21,
                "archive_status_counts": {"notify_me": 5, "not_listed": 16},
            },
            {
                "generated_at": "2026-12-24T12:01:00+00:00",
                "public_events": {"status": "success", "deliveries": 4, "destinations_configured": 7},
                "personal_watchlists": {"status": "not_configured", "configured": False, "dm_deliveries": 0},
                "product_cards": {"status": "success", "created": 2, "edited": 22},
            },
            environ={
                "SCRAPE_OUTCOME": "success",
                "DISCORD_OUTCOME": "success",
                "WORKFLOW_OUTCOME": "success",
                "GITHUB_RUN_ID": "12345",
                "GITHUB_RUN_NUMBER": "47",
                "GITHUB_REPOSITORY": "MagneticHydra/asus-outlet-tracker",
            },
            generated_at="2026-12-24T12:02:00+00:00",
        )
        self.assertEqual(status["scraper"]["parsed_product_count"], 24)
        self.assertEqual(status["scraper"]["product_page_checks"]["ghost_suspected"], 1)
        self.assertEqual(status["catalogue"]["available_priced_count"], 22)
        self.assertEqual(status["discord"]["summary"]["personal_watchlists"]["status"], "not_configured")
        self.assertTrue(status["workflow"]["run_url"].endswith("/actions/runs/12345"))

    def test_failed_scrape_preserves_last_good_snapshot_and_records_failure(self):
        previous = {
            "scraper": {
                "last_successful_at": "2026-12-24T10:00:00+00:00",
                "parsed_product_count": 20,
                "tracked_product_count": 35,
                "events_detected": 1,
                "product_page_checks": {"checked": 8, "reachable": 7, "unknown": 1},
                "parser_note": "HTML card extraction",
            },
            "catalogue": {"available_priced_count": 18, "archive_count": 17},
            "discord": {"last_attempt_at": "2026-12-24T10:01:00+00:00"},
        }
        status = build_system_status(
            previous,
            {},
            {},
            {},
            environ={"SCRAPE_OUTCOME": "failure", "DISCORD_OUTCOME": "skipped", "WORKFLOW_OUTCOME": "failure"},
            generated_at="2026-12-24T11:00:00+00:00",
        )
        self.assertEqual(status["scraper"]["last_successful_at"], "2026-12-24T10:00:00+00:00")
        self.assertEqual(status["scraper"]["parsed_product_count"], 20)
        self.assertEqual(status["scraper"]["last_run_outcome"], "failure")
        self.assertEqual(status["catalogue"]["available_priced_count"], 18)
        self.assertEqual(status["discord"]["last_attempt_at"], "2026-12-24T10:01:00+00:00")
        self.assertEqual(status["workflow"]["outcome"], "failure")

    def test_status_does_not_copy_secret_environment_values(self):
        status = build_system_status(
            {}, {}, {}, {},
            environ={
                "SCRAPE_OUTCOME": "success",
                "DISCORD_OUTCOME": "success",
                "WORKFLOW_OUTCOME": "success",
                "GITHUB_RUN_ID": "123",
                "GITHUB_REPOSITORY": "owner/repo",
                "WATCH_EVENTS_TOKEN": "must-not-leak",
                "DISCORD_BOT_TOKEN": "must-not-leak",
            },
            generated_at="2026-12-24T12:00:00+00:00",
        )
        self.assertNotIn("must-not-leak", str(status))
        self.assertNotIn("WATCH_EVENTS_TOKEN", str(status))
        self.assertNotIn("DISCORD_BOT_TOKEN", str(status))


if __name__ == "__main__":
    unittest.main()
