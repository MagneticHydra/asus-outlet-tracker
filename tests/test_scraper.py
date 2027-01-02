import unittest
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup

from scraper import (
    check_product_url, compact_product, detect_events, update_price_history,
    validate_product_count, verify_product_urls, parse_status, normalize_availability,
    parse_card, recover_name_from_description,
)




class ProductNameParsingTests(unittest.TestCase):
    def test_generic_hot_pick_name_is_recovered_from_its_exact_part_number_heading(self):
        description = (
            "Refurbished Devices ASUS Vivobook S14 M3407KA-SF044WS; "
            "Copilot+ PC (Refurbished Laptop) Part Number: "
            "90NB16P1-M00250-RF"
        )
        self.assertEqual(
            recover_name_from_description(description, "90NB16P1-M00250-RF"),
            "ASUS Vivobook S14 M3407KA-SF044WS",
        )

    def test_description_name_recovery_does_not_use_a_neighbouring_listing(self):
        description = (
            "Refurbished Devices ASUS Vivobook S14 M3407KA-SF044WS; "
            "Part Number: 90NB16P1-M00250-RF "
            "Buy ASUS Vivobook S14 M3407HA-LY751WS"
        )
        self.assertEqual(
            recover_name_from_description(description, "90NB16P1-M00250-RF"),
            "ASUS Vivobook S14 M3407KA-SF044WS",
        )
        self.assertIsNone(
            recover_name_from_description(description, "90NB16E2-M009P0-RF")
        )

    def test_hot_pick_card_gets_verified_product_name_category_and_asus_link(self):
        html = """
        <div class="product-card">
          <a href="https://www.asus.com/in/deals/clearance/">Hot Pick</a>
          <img src="https://www.asus.com/media/Odin/images/header/ROG_normal.svg">
          <p>Refurbished Devices ASUS Vivobook S14 M3407KA-SF044WS;
          Copilot+ PC (Refurbished Laptop) Part Number:
          90NB16P1-M00250-RF ₹60,792.00 ₹93,990.00 Notify Me</p>
        </div>
        """
        soup = BeautifulSoup(html, "html.parser")
        product = parse_card(soup.find("a"), "https://www.asus.com/in/deals/outlet/")
        self.assertEqual(product["name"], "ASUS Vivobook S14 M3407KA-SF044WS")
        self.assertEqual(product["category"], "vivobook")
        self.assertEqual(
            product["url"],
            "https://in.store.asus.com/amd-ai-powered-light-weight-laptop-asus-vivobook-s14-m3407ka-sf044ws-refurbished-laptop.html",
        )
        self.assertIsNone(product["image_url"])


class AvailabilityParsingTests(unittest.TestCase):
    def test_notify_me_wins_over_buy_word_in_product_copy(self):
        self.assertEqual(
            parse_status("Buy the ASUS laptop later. Notify me when this product is in stock."),
            "sold_out_or_notify",
        )

    def test_out_of_stock_product_page_state_is_unavailable(self):
        self.assertEqual(parse_status("Special Price ₹97,993. Out of stock"), "sold_out_or_notify")

    def test_buy_cta_is_available(self):
        self.assertEqual(parse_status("Special Price ₹97,993. Buy"), "available")

    def test_schema_availability_values_are_normalized(self):
        self.assertEqual(normalize_availability("https://schema.org/InStock"), "available")
        self.assertEqual(normalize_availability("https://schema.org/OutOfStock"), "sold_out_or_notify")
        self.assertEqual(normalize_availability("unknown"), "unknown")


class CompactProductTests(unittest.TestCase):
    def test_compact_product_records_last_seen_timestamp(self):
        product = {
            "part_number": "TEST-LAST-SEEN-RF",
            "name": "ASUS Test",
            "availability": "available",
        }
        compact = compact_product(product, "2026-12-23T10:00:00+00:00")
        self.assertEqual(
            compact["last_seen_at"],
            "2026-12-23T10:00:00+00:00",
        )

    def test_compacting_retained_product_preserves_previous_last_seen(self):
        retained = {
            "part_number": "TEST-LAST-SEEN-RF",
            "last_seen_at": "2026-12-22T10:00:00+00:00",
            "missing_from_outlet": True,
        }
        compact = compact_product(retained)
        self.assertEqual(
            compact["last_seen_at"],
            "2026-12-22T10:00:00+00:00",
        )


class ProductUrlVerificationTests(unittest.TestCase):
    def setUp(self):
        self.url = "https://www.asus.com/in/laptops/for-home/vivobook/"
        self.now = "2026-12-24T12:00:00+00:00"

    def fake_response(self, status, url=None):
        response = Mock()
        response.status_code = status
        response.url = url or self.url
        response.text = ""
        response.close.return_value = None
        return response

    def test_product_page_out_of_stock_is_parsed_as_unavailable(self):
        response = self.fake_response(200)
        response.text = "<html><body><button>Notify me when this product is in stock</button><p>Out of stock</p></body></html>"
        result = check_product_url(
            self.url, None, self.now, request_get=Mock(return_value=response)
        )
        self.assertEqual(result["status"], "reachable")
        self.assertEqual(result["availability"], "sold_out_or_notify")

    def test_product_page_buy_cta_is_parsed_as_available(self):
        response = self.fake_response(200)
        response.text = "<html><body><button>Buy</button></body></html>"
        result = check_product_url(
            self.url, None, self.now, request_get=Mock(return_value=response)
        )
        self.assertEqual(result["availability"], "available")

    def test_single_404_is_only_a_first_warning(self):
        response = self.fake_response(404)
        result = check_product_url(self.url, None, self.now, request_get=Mock(return_value=response))
        self.assertEqual(result["status"], "not_found_once")
        self.assertEqual(result["hard_not_found_checks"], 1)
        response.close.assert_called_once()

    def test_two_consecutive_404_or_410_checks_flag_a_suspected_ghost(self):
        first = {"result": "http_404", "hard_not_found_checks": 1}
        second = check_product_url(
            self.url, first, self.now, request_get=Mock(return_value=self.fake_response(410))
        )
        self.assertEqual(second["status"], "ghost_suspected")
        self.assertEqual(second["hard_not_found_checks"], 2)

    def test_403_is_inconclusive_and_resets_not_found_streak(self):
        previous = {"result": "http_404", "hard_not_found_checks": 1}
        result = check_product_url(
            self.url, previous, self.now, request_get=Mock(return_value=self.fake_response(403))
        )
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["hard_not_found_checks"], 0)

    def test_reachable_page_clears_previous_suspicion(self):
        previous = {"result": "http_410", "hard_not_found_checks": 2}
        result = check_product_url(
            self.url, previous, self.now, request_get=Mock(return_value=self.fake_response(200))
        )
        self.assertEqual(result["status"], "reachable")
        self.assertEqual(result["hard_not_found_checks"], 0)

    def test_off_domain_redirect_is_not_trusted(self):
        result = check_product_url(
            self.url,
            None,
            self.now,
            request_get=Mock(return_value=self.fake_response(404, "https://example.com/removed")),
        )
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["result"], "off_domain_redirect")

    def test_non_asus_url_is_not_requested(self):
        getter = Mock()
        result = check_product_url("https://example.com/item", None, self.now, request_get=getter)
        self.assertEqual(result["status"], "unknown")
        getter.assert_not_called()

    def test_unknown_availability_pages_are_checked_before_known_available_pages(self):
        products = {
            "KNOWN": {
                "part_number": "KNOWN",
                "url": "https://www.asus.com/in/product/known",
                "availability": "available",
            },
            "UNKNOWN": {
                "part_number": "UNKNOWN",
                "url": "https://www.asus.com/in/product/unknown",
                "availability": "unknown",
            },
        }
        getter = Mock(return_value=self.fake_response(200))
        with patch("scraper.time.sleep"):
            verify_product_urls(products, {}, self.now, limit=1, request_get=getter)
        self.assertIn("url_check", products["UNKNOWN"])
        self.assertNotIn("url_check", products["KNOWN"])

    def test_checks_are_rotated_and_limited_per_run(self):
        products = {
            f"PART-{index}-RF": {
                "part_number": f"PART-{index}-RF",
                "url": f"https://www.asus.com/in/product/{index}",
                "availability": "available",
            }
            for index in range(10)
        }
        getter = Mock(return_value=self.fake_response(200))
        with patch("scraper.time.sleep"):
            stats = verify_product_urls(products, {}, self.now, limit=3, request_get=getter)
        self.assertEqual(stats["checked"], 3)
        self.assertEqual(getter.call_count, 3)
        self.assertEqual(sum("url_check" in item for item in products.values()), 3)


class DetectEventsTests(unittest.TestCase):
    def setUp(self):
        self.now = "2026-12-18T00:00:00+00:00"
        self.product = {
            "part_number": "TEST-PART-RF",
            "name": "ASUS Test Vivobook",
            "url": "https://www.asus.com/in/test",
            "price_inr": 50000,
            "availability": "available",
            "category": "vivobook",
        }

    def test_no_change_creates_no_events(self):
        self.assertEqual(
            detect_events({"p1": self.product}, {"p1": dict(self.product)}, self.now),
            [],
        )

    def test_new_listing(self):
        events = detect_events({}, {"p1": self.product}, self.now)
        self.assertEqual([event["type"] for event in events], ["new_listing"])

    def test_price_drop(self):
        old = dict(self.product, price_inr=55000)
        events = detect_events({"p1": old}, {"p1": self.product}, self.now)
        self.assertEqual([event["type"] for event in events], ["price_drop"])
        self.assertEqual(events[0]["difference_inr"], 5000)

    def test_price_hike(self):
        old = dict(self.product, price_inr=45000)
        events = detect_events({"p1": old}, {"p1": self.product}, self.now)
        self.assertEqual([event["type"] for event in events], ["price_hike"])
        self.assertEqual(events[0]["difference_inr"], 5000)

    def test_unchanged_price_across_repeated_snapshots_creates_no_event(self):
        snapshot = dict(self.product, price_inr=52792)
        for _ in range(5):
            self.assertEqual(
                detect_events({"p1": snapshot}, {"p1": dict(snapshot)}, self.now),
                [],
            )

    def test_price_drop_then_reversal_is_reported_as_a_hike(self):
        original = dict(self.product, price_inr=52792)
        reduced = dict(self.product, price_inr=49992)
        returned = dict(self.product, price_inr=52792)

        drop = detect_events({"p1": original}, {"p1": reduced}, self.now)
        hike = detect_events({"p1": reduced}, {"p1": returned}, self.now)

        self.assertEqual([event["type"] for event in drop], ["price_drop"])
        self.assertEqual((drop[0]["old_price_inr"], drop[0]["new_price_inr"]), (52792, 49992))
        self.assertEqual([event["type"] for event in hike], ["price_hike"])
        self.assertEqual((hike[0]["old_price_inr"], hike[0]["new_price_inr"]), (49992, 52792))

    def test_missing_price_does_not_create_false_price_event(self):
        previous = dict(self.product, price_inr=52792)
        current = dict(self.product, price_inr=None)
        self.assertEqual(detect_events({"p1": previous}, {"p1": current}, self.now), [])

    def test_price_change_from_unknown_baseline_is_not_reported(self):
        previous = dict(self.product, price_inr=None)
        current = dict(self.product, price_inr=49992)
        self.assertEqual(detect_events({"p1": previous}, {"p1": current}, self.now), [])

    def test_restock(self):
        old = dict(self.product, availability="sold_out_or_notify")
        events = detect_events({"p1": old}, {"p1": self.product}, self.now)
        self.assertEqual([event["type"] for event in events], ["restock"])

    def test_return_after_single_missed_check_is_not_a_restock(self):
        previous = dict(self.product, missing_from_outlet=True, missing_checks=1)
        current = dict(self.product, missing_from_outlet=False, missing_checks=0)
        self.assertEqual(detect_events({"p1": previous}, {"p1": current}, self.now), [])

    def test_listing_removed_alert_waits_for_two_successful_missing_checks(self):
        first_missing = dict(self.product, missing_from_outlet=True, missing_checks=1)
        confirmed_missing = dict(self.product, missing_from_outlet=True, missing_checks=2)
        self.assertEqual(
            detect_events({"p1": self.product}, {"p1": first_missing}, self.now), []
        )
        events = detect_events({"p1": first_missing}, {"p1": confirmed_missing}, self.now)
        self.assertEqual([event["type"] for event in events], ["listing_removed"])
        self.assertEqual(events[0]["product"]["availability"], "available")

    def test_confirmed_missing_listing_does_not_repeat_removal_alert(self):
        before = dict(self.product, missing_from_outlet=True, missing_checks=2)
        after = dict(self.product, missing_from_outlet=True, missing_checks=3)
        self.assertEqual(detect_events({"p1": before}, {"p1": after}, self.now), [])

    def test_reappearance_after_confirmed_removal_is_reported_separately_from_restock(self):
        missing = dict(self.product, missing_from_outlet=True, missing_checks=2)
        current = dict(self.product, missing_from_outlet=False, missing_checks=0)
        events = detect_events({"p1": missing}, {"p1": current}, self.now)
        self.assertEqual([event["type"] for event in events], ["listing_reappeared"])

    def test_reappearance_after_only_one_missing_check_is_not_alerted(self):
        missing = dict(self.product, missing_from_outlet=True, missing_checks=1)
        current = dict(self.product, missing_from_outlet=False, missing_checks=0)
        self.assertEqual(detect_events({"p1": missing}, {"p1": current}, self.now), [])

    def test_reappearance_after_explicit_notify_me_is_a_restock(self):
        old = dict(self.product, availability="sold_out_or_notify", missing_from_outlet=True)
        events = detect_events({"p1": old}, {"p1": self.product}, self.now)
        self.assertEqual([event["type"] for event in events], ["restock"])

    def test_price_drop_and_unavailable_transition_are_both_reported(self):
        old = dict(self.product, price_inr=104993, availability="available")
        new = dict(self.product, price_inr=97993, availability="sold_out_or_notify")
        events = detect_events({"p1": old}, {"p1": new}, self.now)
        self.assertEqual(
            [event["type"] for event in events],
            ["price_drop", "became_unavailable_or_notify"],
        )
        self.assertEqual(events[0]["new_price_inr"], 97993)
        self.assertEqual(events[1]["product"]["availability"], "sold_out_or_notify")

    def test_unknown_to_sold_out_is_reported_once_as_unavailable(self):
        old = dict(self.product, availability="unknown")
        new = dict(self.product, availability="sold_out_or_notify")
        events = detect_events({"p1": old}, {"p1": new}, self.now)
        self.assertEqual([event["type"] for event in events], ["became_unavailable_or_notify"])

    def test_became_unavailable_or_notify(self):
        new = dict(self.product, availability="sold_out_or_notify")
        events = detect_events({"p1": self.product}, {"p1": new}, self.now)
        self.assertEqual(
            [event["type"] for event in events],
            ["became_unavailable_or_notify"],
        )


class PriceHistoryTests(unittest.TestCase):
    def setUp(self):
        self.product = {
            "part_number": "TEST-PART-RF",
            "name": "ASUS Test Vivobook",
            "price_inr": 52792,
            "missing_from_outlet": False,
        }
        self.history = {"products": {}}

    def test_records_initial_price_and_extremes(self):
        update_price_history(
            self.history, {"p1": self.product}, "2026-12-18T00:00:00+00:00"
        )
        record = self.history["products"]["p1"]
        self.assertEqual(record["lowest_price_inr"], 52792)
        self.assertEqual(record["highest_price_inr"], 52792)
        self.assertEqual(len(record["observations"]), 1)

    def test_records_price_changes_and_updates_lowest_highest(self):
        update_price_history(
            self.history, {"p1": self.product}, "2026-12-18T00:00:00+00:00"
        )
        lower = dict(self.product, price_inr=49992)
        update_price_history(
            self.history, {"p1": lower}, "2026-12-18T01:00:00+00:00"
        )
        higher = dict(self.product, price_inr=54992)
        update_price_history(
            self.history, {"p1": higher}, "2026-12-18T02:00:00+00:00"
        )
        record = self.history["products"]["p1"]
        self.assertEqual([x["price_inr"] for x in record["observations"]], [52792, 49992, 54992])
        self.assertEqual(record["lowest_price_inr"], 49992)
        self.assertEqual(record["highest_price_inr"], 54992)

    def test_same_price_is_not_recorded_every_run(self):
        for hour in range(6):
            update_price_history(
                self.history,
                {"p1": self.product},
                f"2026-12-18T{hour:02d}:00:00+00:00",
            )
        self.assertEqual(len(self.history["products"]["p1"]["observations"]), 1)

    def test_same_price_gets_daily_checkpoint(self):
        update_price_history(
            self.history, {"p1": self.product}, "2026-12-18T00:00:00+00:00"
        )
        update_price_history(
            self.history, {"p1": self.product}, "2026-12-19T00:00:00+00:00"
        )
        self.assertEqual(len(self.history["products"]["p1"]["observations"]), 2)

    def test_missing_products_are_not_sampled(self):
        missing = dict(self.product, missing_from_outlet=True)
        update_price_history(
            self.history, {"p1": missing}, "2026-12-18T00:00:00+00:00"
        )
        self.assertEqual(self.history["products"], {})

    def test_unknown_or_invalid_prices_are_skipped(self):
        invalid = dict(self.product, price_inr=None)
        update_price_history(
            self.history, {"p1": invalid}, "2026-12-18T00:00:00+00:00"
        )
        self.assertEqual(self.history["products"], {})


class ProductCountSafetyTests(unittest.TestCase):
    def test_allows_normal_product_count(self):
        history = {"products": {f"p{i}": {} for i in range(35)}}
        validate_product_count(history, 35)
        validate_product_count(history, 20)

    def test_rejects_sudden_large_drop_in_parsed_products(self):
        history = {"products": {f"p{i}": {} for i in range(35)}}
        with self.assertRaisesRegex(RuntimeError, "Refusing to mark missing products unavailable"):
            validate_product_count(history, 8)

    def test_does_not_apply_large_catalogue_guard_to_small_baselines(self):
        history = {"products": {f"p{i}": {} for i in range(5)}}
        validate_product_count(history, 1)

    def test_allows_first_baseline(self):
        validate_product_count(None, 1)



if __name__ == "__main__":
    unittest.main()


from discord_notifier import (
    build_payload, event_role_for, event_webhook_for, make_embed, role_for, webhook_for
)


class DiscordNotifierTests(unittest.TestCase):
    def setUp(self):
        self.event = {
            "type": "price_drop",
            "old_price_inr": 55000,
            "new_price_inr": 50000,
            "difference_inr": 5000,
            "checked_at": "2026-12-18T00:00:00+00:00",
            "product": {
                "name": "ASUS Vivobook Test",
                "category": "vivobook",
                "part_number": "TEST-RF",
                "price_inr": 50000,
                "url": "https://www.asus.com/in/test",
            },
        }

    def test_price_drop_embed_contains_prices(self):
        embed = make_embed(self.event)
        self.assertIn("₹55,000", embed["description"])
        self.assertIn("₹50,000", embed["description"])
        self.assertEqual(embed["url"], "https://www.asus.com/in/test")

    def test_role_mentions_are_explicitly_allowed(self):
        payload = build_payload([self.event], "vivobook", "123456789")
        self.assertEqual(payload["content"], "<@&123456789>")
        self.assertEqual(payload["allowed_mentions"]["roles"], ["123456789"])
        self.assertEqual(payload["allowed_mentions"]["parse"], [])

    def test_unconfigured_role_is_ignored(self):
        self.assertIsNone(role_for("vivobook", {"DISCORD_ROLE_VIVOBOOK": "@everyone"}))

    def test_category_webhook_precedes_fallback(self):
        specific = "https://discord.com/api/webhooks/123/abc"
        fallback = "https://discord.com/api/webhooks/456/def"
        self.assertEqual(webhook_for("vivobook", {
            "DISCORD_WEBHOOK_VIVOBOOK": specific,
            "DISCORD_WEBHOOK_URL": fallback,
        }), specific)

    def test_invalid_webhook_is_rejected(self):
        with self.assertRaises(ValueError):
            webhook_for("vivobook", {"DISCORD_WEBHOOK_VIVOBOOK": "https://example.com/hook"})

    def test_general_event_webhook_mapping(self):
        url = "https://discord.com/api/webhooks/789/xyz"
        self.assertEqual(
            event_webhook_for("price_drop", {"DISCORD_WEBHOOK_PRICE_DROPS": url}),
            url,
        )
        self.assertEqual(
            event_webhook_for("restock", {"DISCORD_WEBHOOK_NEW_LISTINGS_RESTOCKS": url}),
            url,
        )

    def test_unknown_event_has_no_general_webhook(self):
        self.assertIsNone(event_webhook_for("unknown", {}))

    def test_event_roles_map_to_their_channels(self):
        env = {
            "DISCORD_ROLE_NEW_LISTINGS_RESTOCKS": "111111111",
            "DISCORD_ROLE_PRICE_DROPS": "222222222",
            "DISCORD_ROLE_PRICE_HIKES": "333333333",
        }
        self.assertEqual(event_role_for("new_listing", env), "111111111")
        self.assertEqual(event_role_for("restock", env), "111111111")
        self.assertEqual(event_role_for("price_drop", env), "222222222")
        self.assertEqual(event_role_for("price_hike", env), "333333333")
        self.assertIsNone(event_role_for("became_unavailable_or_notify", env))

    def test_invalid_event_role_is_ignored(self):
        self.assertIsNone(event_role_for("price_drop", {"DISCORD_ROLE_PRICE_DROPS": "@everyone"}))

    def test_event_role_payload_allows_only_that_role(self):
        payload = build_payload([self.event], "other", event_role_for(
            "price_drop", {"DISCORD_ROLE_PRICE_DROPS": "222222222"}
        ))
        self.assertEqual(payload["content"], "<@&222222222>")
        self.assertEqual(payload["allowed_mentions"]["roles"], ["222222222"])
        self.assertEqual(payload["allowed_mentions"]["parse"], [])
