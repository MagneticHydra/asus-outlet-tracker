import hashlib
import json
import unittest
from unittest.mock import Mock, patch

from product_details import extract_specs_from_text, parse_official_product_page, extract_included_benefit
from discord_notifier import (
    apply_events_to_state,
    card_targets,
    cleanup_legacy_master_feed_posts,
    discord_configuration_status,
    build_price_leaderboard_embed,
    build_price_leaderboard_data,
    current_status,
    edit_card,
    make_product_embed,
    sync_product_cards,
    send_watch_events,
    build_notification_status,
)


class ProductDetailsTests(unittest.TestCase):
    def test_extracts_only_specs_explicitly_stated_in_outlet_description(self):
        description = (
            "Featuring a Snapdragon® X Series CPU, 512GB PCIe SSD, and "
            "16GB LPDDR5X RAM. The 16:10 FHD+ NanoEdge display with Dolby Atmos "
            "audio delivers stunning visuals. Stay connected with WiFi 6E."
        )
        specs = extract_specs_from_text(description)
        self.assertEqual(specs["cpu"], "Snapdragon® X Series CPU")
        self.assertEqual(specs["ram"], "16GB LPDDR5X RAM")
        self.assertEqual(specs["storage"], "512GB PCIe SSD")
        self.assertIn("16:10 FHD+ NanoEdge display", specs["display"])
        self.assertEqual(specs["wifi"], "Wi-Fi 6E")

    def test_extracts_amd_cpu_and_nvidia_gpu(self):
        description = (
            "Powered by the AMD Ryzen™ 9 8940HX processor and the "
            "NVIDIA® GeForce RTX™ 5050 Laptop GPU."
        )
        specs = extract_specs_from_text(description)
        self.assertEqual(specs["cpu"], "AMD Ryzen™ 9 8940HX processor")
        self.assertEqual(specs["gpu"], "NVIDIA® GeForce RTX™ 5050 Laptop GPU")

    def test_extracts_ryzen_ai_hx_and_integrated_gpu_model(self):
        description = (
            "Powered by AMD Ryzen AI 9 HX 370 with AMD Radeon 890M graphics."
        )
        specs = extract_specs_from_text(description)
        self.assertEqual(specs["cpu"], "AMD Ryzen AI 9 HX 370")
        self.assertEqual(specs["gpu"], "AMD Radeon 890M graphics")

    def test_extracts_intel_arc_model(self):
        specs = extract_specs_from_text("Featuring Intel Arc  graphics for visuals.")
        self.assertEqual(specs["gpu"], "Intel Arc graphics")

    def test_does_not_invent_missing_specs(self):
        specs = extract_specs_from_text(
            "A slim refurbished notebook for everyday work and study."
        )
        self.assertEqual(specs, {})

    def test_reads_specs_only_after_exact_asus_refurb_sku_matches(self):
        html = """
        <html><body>
          Model Number - X1607QA-MB050WS-RF
          Part Number - 90NB15Z2-M005U0-RF
          Tech Specs
          Processor | Snapdragon® X X1 26 100 Processor (30MB Cache, up to 2.97GHz, 8 cores, 8 Threads)
          Graphics Card | Qualcomm® Adreno™ GPU
          Display | 40.64 cms (16) WUXGA (1920 x 1200) Display || 60Hz || 300nits
          Memory | 16GB LPDDR5X on board RAM
          Storage | 512GB M.2 NVMe™ PCIe® 4.0 SSD
          WiFi | Wi-Fi 6E (802.11ax)
          Weight (kg) | 1.88
        </body></html>
        """
        specs, benefit = parse_official_product_page(
            html,
            expected_part_number="90NB15Z2-M005U0-RF",
            expected_model_number="X1607QA-MB050WS",
        )
        self.assertIn("Snapdragon® X X1 26 100", specs["cpu"])
        self.assertEqual(specs["gpu"], "Qualcomm® Adreno™ GPU")
        self.assertIn("16GB LPDDR5X", specs["ram"])
        self.assertIn("512GB", specs["storage"])
        self.assertIn("WUXGA", specs["display"])
        self.assertEqual(specs["wifi"], "Wi-Fi 6E (802.11ax)")
        self.assertEqual(specs["weight"], "1.88 kg")
        self.assertIsNone(benefit)

    def test_rejects_official_page_with_a_different_part_number(self):
        html = "<html><body>Model Number - X1607QA-MB050WS Part Number - WRONG-PART-RF</body></html>"
        with self.assertRaisesRegex(ValueError, "exact refurbished part number"):
            parse_official_product_page(
                html,
                expected_part_number="90NB15Z2-M005U0-RF",
                expected_model_number="X1607QA-MB050WS",
            )

    def test_extracts_an_explicit_included_coupon_only(self):
        self.assertEqual(
            extract_included_benefit("Includes\nBEATTHEHIKE10 (-₹31,529)"),
            "BEATTHEHIKE10 (-₹31,529)",
        )
        self.assertIsNone(extract_included_benefit("Includes\n1 Unit Laptop"))



class PersistentCardTests(unittest.TestCase):
    def setUp(self):
        self.product = {
            "part_number": "90NB-TEST-RF",
            "name": "ASUS Vivobook Test",
            "url": "https://in.store.asus.com/test-product.html",
            "image_url": "https://in.store.asus.com/media/test-product.jpg",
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

    def test_unknown_initial_availability_does_not_create_fake_restock(self):
        product = dict(self.product, availability="unknown")
        state = apply_events_to_state({}, product, [], self.now)
        self.assertIsNone(state["unavailable_since"])

        available = dict(self.product, availability="available")
        confirmed = apply_events_to_state(state, available, [], "2026-12-18T10:30:00+00:00")
        self.assertNotIn("restocked_after_seconds", confirmed)
        self.assertEqual(confirmed["availability"], "available")
        self.assertEqual(confirmed["last_transition"], "status_confirmed")

    def test_temporary_unknown_check_does_not_reset_available_since(self):
        state = {
            "availability": "available",
            "first_seen_at": "2026-12-18T09:00:00+00:00",
            "available_since": "2026-12-18T09:00:00+00:00",
            "unavailable_since": None,
            "last_transition": "baseline",
        }
        unknown = dict(self.product, availability="unknown")
        during_unknown = apply_events_to_state(state, unknown, [], self.now)
        self.assertEqual(during_unknown["available_since"], "2026-12-18T09:00:00+00:00")
        self.assertIsNone(during_unknown["unavailable_since"])

        available = dict(self.product, availability="available")
        confirmed = apply_events_to_state(
            during_unknown, available, [], "2026-12-18T10:30:00+00:00"
        )
        self.assertNotIn("restocked_after_seconds", confirmed)
        self.assertEqual(confirmed["last_transition"], "baseline")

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
        product = dict(
            self.product,
            availability="sold_out_or_notify",
            missing_from_outlet=True,
        )
        state = {
            "availability": "sold_out_or_notify",
            "unavailable_since": "2026-12-18T10:00:00+00:00",
        }
        label, color = current_status(product, state, self.now)
        self.assertIn("Recently Removed", label)
        self.assertEqual(color, 0xF1C40F)

    def test_first_missing_check_shows_recently_removed_even_if_last_status_was_available(self):
        product = dict(self.product, availability="available", missing_from_outlet=True)
        state = {"availability": "available", "unavailable_since": None}
        label, color = current_status(product, state, self.now)
        self.assertIn("Recently Removed", label)
        self.assertEqual(color, 0xF1C40F)

    def test_old_missing_listing_uses_grey_unconfirmed_state(self):
        product = dict(
            self.product,
            availability="available",
            missing_from_outlet=True,
            missing_since="2026-12-18T07:00:00+00:00",
        )
        label, color = current_status(product, {}, self.now)
        self.assertIn("Availability Unconfirmed", label)
        self.assertEqual(color, 0x95A5A6)

    def test_recent_missing_listing_embed_explains_uncertainty(self):
        product = dict(
            self.product,
            availability="available",
            missing_from_outlet=True,
            missing_since=self.now,
        )
        embed = make_product_embed(product, {"availability": "available"}, self.now)
        availability = next(
            field["value"] for field in embed["fields"]
            if field["name"] == "📦 Availability"
        )
        self.assertIn("Recently removed", availability)
        self.assertIn("may return", availability)
        self.assertEqual(embed["color"], 0xF1C40F)

    def test_old_missing_listing_embed_does_not_claim_sold_out(self):
        product = dict(
            self.product,
            availability="available",
            missing_from_outlet=True,
            missing_since="2026-12-18T07:00:00+00:00",
        )
        embed = make_product_embed(product, {"availability": "available"}, self.now)
        availability = next(
            field["value"] for field in embed["fields"]
            if field["name"] == "📦 Availability"
        )
        self.assertIn("stock unconfirmed", availability)
        self.assertNotIn("unavailable", availability.lower())
        self.assertEqual(embed["color"], 0x95A5A6)

    def test_notify_me_state_is_not_mislabelled_recently_removed(self):
        product = dict(self.product, availability="sold_out_or_notify")
        state = {
            "availability": "sold_out_or_notify",
            "unavailable_since": "2026-12-18T10:00:00+00:00",
        }
        label, color = current_status(product, state, self.now)
        self.assertIn("Temporarily Unavailable", label)
        self.assertEqual(color, 0xE74C3C)

    def test_long_unavailability_uses_red_state(self):
        product = dict(self.product, availability="sold_out_or_notify")
        state = {
            "availability": "sold_out_or_notify",
            "unavailable_since": "2026-12-16T10:00:00+00:00",
        }
        label, color = current_status(product, state, self.now)
        self.assertIn("Temporarily Unavailable", label)
        self.assertEqual(color, 0xE74C3C)


    def test_notification_status_exposes_counts_but_no_private_credentials(self):
        status = build_notification_status(
            checked_at=self.now,
            event_deliveries=3,
            event_error=False,
            event_destinations_configured=7,
            watchlists_configured=True,
            watch_dm_deliveries=2,
            watch_error=False,
            cards_created=1,
            cards_edited=20,
        )
        self.assertEqual(status["public_events"]["deliveries"], 3)
        self.assertEqual(status["public_events"]["destinations_configured"], 7)
        self.assertEqual(status["personal_watchlists"]["dm_deliveries"], 2)
        self.assertEqual(status["product_cards"]["edited"], 20)
        self.assertNotIn("token", str(status).lower())
        self.assertNotIn("webhook", str(status).lower())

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
    
    @patch("discord_notifier.requests.post")
    def test_personal_watch_events_forward_latest_enriched_product(self, mock_post):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"sent": 2, "complete": True}
        mock_post.return_value = response
        event = {
            "type": "price_drop",
            "product_key": "90NB-TEST-RF",
            "checked_at": self.now,
            "old_price_inr": 60000,
            "new_price_inr": 55000,
            "product": {"name": "old name", "part_number": "90NB-TEST-RF"},
        }
        latest = [dict(self.product, specs={"cpu": "Verified CPU"})]
        sent = send_watch_events(
            [event],
            latest,
            environ={
                "WATCH_EVENTS_URL": "https://watch.example.workers.dev/watch-events",
                "WATCH_EVENTS_TOKEN": "secret-token",
            },
        )
        self.assertEqual(sent, 2)
        payload = mock_post.call_args.kwargs["json"]["events"][0]
        self.assertEqual(payload["product"]["name"], self.product["name"])
        self.assertEqual(payload["product"]["specs"]["cpu"], "Verified CPU")
        self.assertEqual(
            mock_post.call_args.kwargs["headers"]["Authorization"],
            "Bearer secret-token",
        )

    @patch("discord_notifier.requests.post")
    def test_personal_watch_delivery_is_skipped_when_not_configured(self, mock_post):
        sent = send_watch_events([{"type": "price_drop"}], [self.product], environ={})
        self.assertEqual(sent, 0)
        mock_post.assert_not_called()


    def test_page_health_warning_does_not_change_stock_availability(self):
        product = dict(
            self.product,
            url_check={
                "status": "ghost_suspected",
                "result": "http_404",
                "http_status": 404,
                "hard_not_found_checks": 2,
                "checked_at": self.now,
            },
        )
        state = {
            "availability": "available",
            "first_seen_at": self.now,
            "last_transition": "baseline",
        }
        embed = make_product_embed(product, state, self.now)
        field = next(
            item for item in embed["fields"]
            if item["name"] == "🔎 Outlet Page Check"
        )
        self.assertIn("HTTP 404", field["value"])
        self.assertIn("stock status is unchanged", field["value"])
        self.assertEqual(product["availability"], "available")

    def test_public_price_feed_includes_page_health_metadata(self):
        product = dict(
            self.product,
            url_check={
                "status": "ghost_suspected",
                "http_status": 404,
                "hard_not_found_checks": 2,
            },
        )
        data = build_price_leaderboard_data(
            [product], {"products": {}}, self.now
        )
        self.assertEqual(
            data["products"][0]["url_check"]["status"],
            "ghost_suspected",
        )

    def test_compact_event_embed_shows_previous_and_new_price(self):
        state = {
            "availability": "available",
            "last_price_event": {
                "type": "price_drop",
                "old_price_inr": 60000,
                "new_price_inr": 55000,
                "difference_inr": 5000,
                "checked_at": self.now,
            },
        }
        embed = make_product_embed(self.product, state, self.now)
        fields = {field["name"]: field["value"] for field in embed["fields"]}
        self.assertEqual(
            fields["📉 Price change"],
            "₹60,000 → ₹55,000  ·  Down ₹5,000",
        )

    def test_embed_shows_lowest_recorded_price_and_observation_count(self):
        state = {
            "availability": "available",
            "first_seen_at": self.now,
            "last_transition": "baseline",
        }
        archive = {
            "products": {
                "90NB-TEST-RF": {
                    "lowest_price_inr": 45000,
                    "observations": [
                        {"checked_at": self.now, "price_inr": 50000},
                        {"checked_at": self.now, "price_inr": 45000},
                    ],
                }
            }
        }
        embed = make_product_embed(self.product, state, self.now, archive)
        history = next(
            field["value"] for field in embed["fields"]
            if field["name"] == "📉 Price history"
        )
        self.assertIn("₹45,000", history)
        self.assertIn("₹5,000 above", history)
        self.assertIn("2", history)

    def test_price_sparkline_shows_recent_direction(self):
        from discord_notifier import price_sparkline

        observations = [{'price_inr': 60000}, {'price_inr': 55000}, {'price_inr': 50000}]
        sparkline = price_sparkline(observations)
        self.assertEqual(len(sparkline), 3)
        self.assertGreater(sparkline[0], sparkline[-1])

    def test_embed_marks_recorded_low_and_includes_trend(self):
        state = {'availability': 'available', 'first_seen_at': self.now}
        archive = {'products': {'90NB-TEST-RF': {
            'lowest_price_inr': 50000,
            'observations': [
                {'checked_at': '2026-12-17T10:00:00+00:00', 'price_inr': 60000},
                {'checked_at': self.now, 'price_inr': 50000},
            ],
        }}}
        embed = make_product_embed(self.product, state, self.now, archive)
        history = next(field['value'] for field in embed['fields'] if field['name'] == '📉 Price history')
        self.assertIn('Trend (old → new)', history)
        self.assertIn('At the lowest price recorded', history)

    def test_embed_omits_price_history_when_no_archive_exists(self):
        state = {"availability": "available", "first_seen_at": self.now}
        embed = make_product_embed(self.product, state, self.now)
        self.assertNotIn("📉 Price history", [field["name"] for field in embed["fields"]])

    def test_product_embed_has_only_precise_specs_and_included_code_with_real_newlines(self):
        product = dict(
            self.product,
            included_benefit="BEATTHEHIKE10 (-₹31,529)",
            specs={
                "cpu": "Intel Core Ultra 7 155H",
                "gpu": "Intel Arc Graphics",
                "ram": "16GB LPDDR5X",
                "storage": "512GB PCIe SSD",
                "display": "14-inch WUXGA OLED, 120Hz",
            },
        )
        archive = {
            "products": {
                "90NB-TEST-RF": {
                    "lowest_price_inr": 48000,
                    "observations": [
                        {"checked_at": "2026-12-17T10:00:00+00:00", "price_inr": 48000},
                        {"checked_at": self.now, "price_inr": 50000},
                    ],
                }
            }
        }
        embed = make_product_embed(product, {"availability": "available"}, self.now, archive)
        fields = {field["name"]: field["value"] for field in embed["fields"]}
        self.assertEqual(fields["🎟️ Includes"], "BEATTHEHIKE10 (-₹31,529)")
        self.assertEqual(fields["⚙️ CPU"], "Intel Core Ultra 7 155H")
        self.assertEqual(fields["🎮 GPU"], "Intel Arc Graphics")
        self.assertNotIn("🏷️ Offers / Coupons", fields)
        history = fields["📉 Price history"]
        self.assertIn("\n", history)
        self.assertNotIn("\\n", history)


    def test_price_leaderboard_ranks_only_confirmed_available_products(self):
        cheap = dict(self.product, part_number='CHEAP-RF', name='ASUS Vivobook Cheap', price_inr=30000)
        expensive = dict(self.product, part_number='EXPENSIVE-RF', name='ASUS Zenbook Expensive', price_inr=70000, category='zenbook')
        missing = dict(self.product, part_number='MISSING-RF', name='Missing Laptop', price_inr=10000, missing_from_outlet=True)
        notify = dict(self.product, part_number='NOTIFY-RF', name='Notify Laptop', price_inr=20000, availability='sold_out_or_notify')
        archive = {'products': {
            'CHEAP-RF': {'lowest_price_inr': 30000},
            'EXPENSIVE-RF': {'lowest_price_inr': 65000},
            'MISSING-RF': {'lowest_price_inr': 9000},
        }}
        embed = build_price_leaderboard_embed([expensive, missing, notify, cheap], archive, self.now)
        cheapest = embed['fields'][0]['value']
        records = embed['fields'][1]['value']
        self.assertLess(cheapest.index('₹30,000'), cheapest.index('₹70,000'))
        self.assertNotIn('Missing Laptop', cheapest)
        self.assertNotIn('Notify Laptop', cheapest)
        self.assertIn('ASUS Vivobook Cheap', records)
        self.assertNotIn('ASUS Zenbook Expensive', records)

    def test_machine_readable_leaderboard_exports_sorted_safe_snapshot(self):
        cheap = dict(self.product, part_number='CHEAP-RF', name='Cheap ASUS', price_inr=30000, original_price_inr=40000)
        pricey = dict(self.product, part_number='PRICEY-RF', name='Pricey ASUS', price_inr=70000)
        hidden = dict(self.product, part_number='HIDDEN-RF', name='Unavailable ASUS', availability='unknown')
        archive = {'products': {'CHEAP-RF': {'lowest_price_inr': 30000, 'observations': [{'price_inr': 35000}, {'price_inr': 30000}]}}}
        data = build_price_leaderboard_data([pricey, hidden, cheap], archive, self.now)
        self.assertEqual(data['available_priced_count'], 2)
        self.assertEqual(len(data['products']), 2)
        self.assertEqual(data['products'][0]['part_number'], 'CHEAP-RF')
        self.assertEqual(data['cheapest_available'][0]['part_number'], 'CHEAP-RF')
        self.assertEqual(data['cheapest_available'][0]['savings_inr'], 10000)
        self.assertTrue(data['cheapest_available'][0]['at_recorded_low'])
        self.assertEqual(data['cheapest_available'][0]['observations'], 2)
        self.assertEqual(data['cheapest_available'][0]['price_trend'], [35000, 30000])
        self.assertEqual(len(data['at_or_below_recorded_low']), 1)
        self.assertNotIn('Unavailable ASUS', [item['name'] for item in data['products']])
        self.assertIn('Unavailable ASUS', [item['name'] for item in data['archive_products']])

    def test_public_feed_keeps_spec_provenance_and_missing_fields_for_both_views(self):
        archived = dict(
            self.product,
            part_number="ARCHIVED-TEST-RF",
            name="Archived ASUS test",
            availability="unknown",
            price_inr=None,
        )
        details = {
            self.product["part_number"]: {
                "status": "partial",
                "missing_core_specs": ["gpu", "ram", "storage"],
                "spec_source": {
                    "level": "verified_model_fallback",
                    "label": "Exact ASUS outlet part/model match + model-family Tech Specs",
                    "url": "https://www.asus.com/in/laptops/example/techspec/",
                },
                "specs": {"cpu": "Intel Core 5", "display": "FHD 60Hz"},
            },
            "ARCHIVED-TEST-RF": {
                "status": "ok",
                "missing_core_specs": [],
                "spec_source": {
                    "level": "exact_sku_page",
                    "label": "Exact refurbished ASUS product page",
                    "url": "https://in.store.asus.com/example.html",
                },
                "specs": {"cpu": "AMD Ryzen 7", "gpu": "Radeon", "ram": "16GB", "storage": "1TB", "display": "WQXGA"},
            },
        }
        data = build_price_leaderboard_data(
            [self.product, archived],
            {"products": {}},
            self.now,
            product_details=details,
        )
        available = data["products"][0]
        past = data["archive_products"][0]
        self.assertEqual(available["spec_status"], "partial")
        self.assertEqual(available["missing_core_specs"], ["gpu", "ram", "storage"])
        self.assertEqual(available["spec_source"]["level"], "verified_model_fallback")
        self.assertEqual(past["spec_status"], "ok")
        self.assertEqual(past["missing_core_specs"], [])
        self.assertEqual(past["spec_source"]["level"], "exact_sku_page")

    def test_historical_catalogue_separates_removed_from_notify_me(self):
        notify = dict(
            self.product,
            part_number="NOTIFY-RF",
            name="Notify Me ASUS",
            availability="sold_out_or_notify",
        )
        removed = dict(
            self.product,
            part_number="REMOVED-RF",
            name="Removed ASUS",
            availability="sold_out_or_notify",
            missing_from_outlet=True,
            missing_checks=3,
            missing_since="2026-12-20T10:00:00+00:00",
            last_seen_at="2026-12-19T10:00:00+00:00",
        )
        unknown = dict(
            self.product,
            part_number="UNKNOWN-RF",
            name="Unknown ASUS",
            availability="unknown",
            price_inr=None,
        )
        history = {
            "products": {
                "REMOVED-RF": {
                    "lowest_price_inr": 45000,
                    "highest_price_inr": 52000,
                    "observations": [
                        {"checked_at": "2026-12-19T10:00:00+00:00", "price_inr": 50000}
                    ],
                }
            }
        }
        details = {
            "REMOVED-RF": {
                "specs": {"cpu": "Intel Core 5"},
                "description": "Previously listed model",
                "condition": "ASUS refurbished",
            }
        }
        data = build_price_leaderboard_data(
            [self.product, notify, removed, unknown],
            history,
            self.now,
            product_details=details,
        )
        self.assertEqual(data["available_priced_count"], 1)
        self.assertEqual(data["archive_count"], 3)
        by_key = {item["part_number"]: item for item in data["archive_products"]}
        self.assertEqual(by_key["NOTIFY-RF"]["archive_status"], "notify_me")
        self.assertEqual(by_key["REMOVED-RF"]["archive_status"], "not_listed")
        self.assertEqual(
            by_key["REMOVED-RF"]["status_label"],
            "Not listed · confirmed absent",
        )
        self.assertEqual(by_key["REMOVED-RF"]["last_seen_price_inr"], 50000)
        self.assertEqual(
            by_key["REMOVED-RF"]["last_seen_at"],
            "2026-12-19T10:00:00+00:00",
        )
        self.assertEqual(by_key["REMOVED-RF"]["specs"]["cpu"], "Intel Core 5")
        self.assertEqual(
            by_key["UNKNOWN-RF"]["archive_status"],
            "availability_unconfirmed",
        )

    def test_price_leaderboard_handles_empty_confirmed_catalogue(self):
        unavailable = dict(self.product, availability='unknown')
        embed = build_price_leaderboard_embed([unavailable], {'products': {}}, self.now)
        self.assertIn('No currently available products', embed['fields'][0]['value'])
        self.assertIn('No products have reached a recorded low', embed['fields'][1]['value'])

    def test_card_targets_keep_persistent_cards_out_of_master_event_feed(self):
        hooks = {
            "DISCORD_WEBHOOK_VIVOBOOK": "https://discord.com/api/webhooks/111/abc",
            "DISCORD_WEBHOOK_NEW_LISTINGS_RESTOCKS": "https://discord.com/api/webhooks/222/def",
        }
        self.assertEqual(
            card_targets(self.product, hooks),
            [("category_vivobook", hooks["DISCORD_WEBHOOK_VIVOBOOK"])],
        )

    @patch("discord_notifier.write_store")
    @patch("discord_notifier.create_card")
    @patch("discord_notifier.edit_card", return_value=True)
    @patch("discord_notifier.card_targets", return_value=[
        ("category_vivobook", "https://discord.com/api/webhooks/123/token")
    ])
    @patch("discord_notifier.read_json")
    def test_sync_edits_existing_product_message_instead_of_reposting(
        self, mock_read, _mock_targets, mock_edit, mock_create, _mock_write
    ):
        state = {
            "availability": "available",
            "first_seen_at": self.now,
            "last_transition": "baseline",
            "last_transition_at": self.now,
        }
        embed = make_product_embed(self.product, state, self.now)
        embed_hash = hashlib.sha256(
            json.dumps(embed, sort_keys=True).encode("utf-8")
        ).hexdigest()
        mock_read.return_value = {
            "products": {
                "90NB-TEST-RF": {
                    "state": state,
                    "messages": {
                        "category_vivobook": {
                            "message_id": "987654321",
                            "embed_hash": "old-hash",
                        }
                    },
                }
            }
        }

        created, edited = sync_product_cards(
            [self.product], [], self.now, environ={}
        )

        self.assertEqual((created, edited), (0, 1))
        mock_edit.assert_called_once_with(
            "https://discord.com/api/webhooks/123/token",
            "987654321",
            embed,
        )
        mock_create.assert_not_called()
        self.assertNotEqual(embed_hash, "old-hash")

    @patch("discord_notifier.write_store")
    @patch("discord_notifier.send_notice")
    def test_event_outbox_does_not_send_same_event_twice(self, mock_send, _mock_write):
        from discord_notifier import send_events

        event = {
            "type": "price_drop",
            "product_key": "90NB-TEST-RF",
            "checked_at": self.now,
            "old_price_inr": 55000,
            "new_price_inr": 50000,
            "product": dict(self.product),
        }
        env = {
            "DISCORD_WEBHOOK_VIVOBOOK": "https://discord.com/api/webhooks/111/abc",
            "DISCORD_WEBHOOK_PRICE_DROPS": "https://discord.com/api/webhooks/222/def",
            "DISCORD_ROLE_VIVOBOOK": "1111",
            "DISCORD_ROLE_PRICE_DROPS": "2222",
        }
        store = {"products": {}}
        first = send_events([event], env, store)
        second = send_events([event], env, store)
        self.assertEqual(first, 2)
        self.assertEqual(second, 0)
        self.assertEqual(mock_send.call_count, 2)
        calls = [call.args for call in mock_send.call_args_list]
        self.assertTrue(any(
            args[0] == env["DISCORD_WEBHOOK_VIVOBOOK"]
            and args[2] == env["DISCORD_ROLE_VIVOBOOK"]
            and args[1].startswith("<@&1111>")
            for args in calls
        ))
        self.assertTrue(any(
            args[0] == env["DISCORD_WEBHOOK_PRICE_DROPS"]
            and args[2] == env["DISCORD_ROLE_PRICE_DROPS"]
            and args[1].startswith("<@&2222>")
            for args in calls
        ))

    @patch("discord_notifier.write_store")
    @patch("discord_notifier.read_json")
    @patch("discord_notifier.send_notice")
    def test_event_alert_sends_full_embed_from_enriched_latest_product(
        self, mock_send, mock_read_json, _mock_write
    ):
        from discord_notifier import LATEST_FILE, PRICE_HISTORY_FILE, send_events

        event_product = {key: value for key, value in self.product.items() if key != "specs"}
        enriched_product = dict(
            self.product,
            included_benefit="BEATTHEHIKE10 (-₹12,000)",
            specs={
                "cpu": "AMD Ryzen 5 5625U",
                "gpu": "AMD Radeon Graphics",
                "ram": "16GB DDR4-3200MHz",
                "storage": "512GB SSD",
                "display": "15.6-inch FHD IPS",
            },
        )
        mock_read_json.side_effect = lambda path, default: (
            {"products": [enriched_product]}
            if path == LATEST_FILE
            else {"products": {}}
            if path == PRICE_HISTORY_FILE
            else default
        )
        event = {
            "type": "new_listing",
            "product_key": self.product["part_number"],
            "checked_at": self.now,
            "product": event_product,
        }
        env = {
            "DISCORD_WEBHOOK_VIVOBOOK": "https://discord.com/api/webhooks/111/abc",
            "DISCORD_ROLE_VIVOBOOK": "1111",
        }

        self.assertEqual(send_events([event], env, {"products": {}}), 1)
        self.assertEqual(mock_send.call_count, 1)
        embed = mock_send.call_args.kwargs["embed"]
        fields = {field["name"]: field["value"] for field in embed["fields"]}
        self.assertEqual(embed["title"], "🆕 Product Added")
        self.assertEqual(fields["⚙️ CPU"], "AMD Ryzen 5 5625U")
        self.assertEqual(fields["🎮 GPU"], "AMD Radeon Graphics")
        self.assertEqual(fields["💾 RAM"], "16GB DDR4-3200MHz")
        self.assertEqual(fields["💽 Storage"], "512GB SSD")
        self.assertEqual(fields["🖥️ Display"], "15.6-inch FHD IPS")
        self.assertEqual(fields["🎟️ Includes"], "BEATTHEHIKE10 (-₹12,000)")
        self.assertIn("₹50,000", fields["💰 Price"])

    @patch("discord_notifier.write_store")
    @patch("discord_notifier.send_notice")
    def test_event_outbox_retries_only_failed_destination(self, mock_send, _mock_write):
        from discord_notifier import send_events

        event = {
            "type": "price_drop",
            "product_key": "90NB-TEST-RF",
            "checked_at": self.now,
            "old_price_inr": 55000,
            "new_price_inr": 50000,
            "product": dict(self.product),
        }
        env = {
            "DISCORD_WEBHOOK_VIVOBOOK": "https://discord.com/api/webhooks/111/abc",
            "DISCORD_WEBHOOK_PRICE_DROPS": "https://discord.com/api/webhooks/222/def",
        }
        store = {"products": {}}
        mock_send.side_effect = [None, RuntimeError("temporary Discord failure"), None]
        with self.assertRaises(RuntimeError):
            send_events([event], env, store)
        self.assertEqual(send_events([event], env, store), 1)
        self.assertEqual(mock_send.call_count, 3)
        record = next(iter(store["event_outbox"].values()))
        self.assertEqual(len(record["delivered_targets"]), 2)
        self.assertIn("completed_at", record)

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


    def test_leaderboard_uses_real_line_breaks_and_splits_long_fields(self):
        products = [
            dict(
                self.product,
                part_number=f"PART-{index}-RF",
                name=f"ASUS Vivobook model {index} with a deliberately long product title",
                url=f"https://www.asus.com/in/product/model-{index}",
                price_inr=30000 + index,
            )
            for index in range(12)
        ]
        embed = build_price_leaderboard_embed(products, {"products": {}}, self.now, limit=12)
        self.assertGreater(len(embed["fields"]), 2)
        for field in embed["fields"]:
            self.assertLessEqual(len(field["value"]), 1024)
            self.assertNotIn("\\\\n", field["value"])
        self.assertIn("\n", embed["fields"][0]["value"])

    @patch("discord_notifier.write_store")
    @patch("discord_notifier.delete_card")
    @patch("discord_notifier.read_json")
    def test_cleanup_removes_only_legacy_posts_from_master_feed(
        self, mock_read, mock_delete, _mock_write
    ):
        master = "https://discord.com/api/webhooks/222/master"
        store = {
            "products": {
                "PART-RF": {
                    "messages": {
                        "category_vivobook": {"message_id": "category-1"},
                        "master_listings": {"message_id": "master-1"},
                    }
                }
            },
            "offers": {
                "offer-a": {"message_id": "offer-1"},
                "offer-b": {"message_id": "offer-2", "destination": "offers"},
            },
            "price_leaderboard": {"message_id": "leaderboard-1"},
        }
        mock_read.return_value = store

        result = cleanup_legacy_master_feed_posts({
            "DISCORD_WEBHOOK_NEW_LISTINGS_RESTOCKS": master,
        })

        self.assertEqual(result, (3, 0))
        self.assertEqual(
            [call.args for call in mock_delete.call_args_list],
            [
                (master, "master-1"),
                (master, "offer-1"),
                (master, "leaderboard-1"),
            ],
        )
        self.assertIn("category_vivobook", store["products"]["PART-RF"]["messages"])
        self.assertNotIn("master_listings", store["products"]["PART-RF"]["messages"])
        self.assertEqual(store["offers"], {"offer-b": {"message_id": "offer-2", "destination": "offers"}})
        self.assertNotIn("price_leaderboard", store)


    def test_discord_configuration_status_checks_webhooks_and_numeric_roles(self):
        env = {
            "DISCORD_WEBHOOK_VIVOBOOK": "https://discord.com/api/webhooks/123/token",
            "DISCORD_ROLE_VIVOBOOK": "111111111",
            "DISCORD_WEBHOOK_PRICE_DROPS": "https://discord.com/api/webhooks/456/token",
            "DISCORD_ROLE_PRICE_DROPS": "222222222",
            "DISCORD_WEBHOOK_PRICE_HIKES": "not-a-webhook",
            "DISCORD_ROLE_PRICE_HIKES": "@Price Hikes",
        }
        status = {
            item["destination"]: item
            for item in discord_configuration_status(env)
        }
        self.assertEqual(status["#vivobook"]["webhook"], "valid")
        self.assertEqual(status["#vivobook"]["role"], "numeric ID configured")
        self.assertEqual(status["#price-drops"]["webhook"], "valid")
        self.assertEqual(status["#price-drops"]["role"], "numeric ID configured")
        self.assertEqual(status["#price-hikes"]["webhook"], "invalid")
        self.assertEqual(status["#price-hikes"]["role"], "not configured")
        self.assertEqual(status["#unavailable"]["role"], "not configured")


    def test_product_embed_only_shows_verified_specs_without_empty_placeholders(self):
        product = dict(self.product, specs={"gpu": "NVIDIA GeForce RTX 5050 GPU"})
        embed = make_product_embed(product, {"availability": "available"}, self.now)
        fields = {field["name"]: field["value"] for field in embed["fields"]}
        self.assertIn("🎮 GPU", fields)
        for name in ("⚙️ CPU", "💾 RAM", "💽 Storage", "🖥️ Display"):
            self.assertNotIn(name, fields)
        self.assertNotIn("Not reported", str(embed))
        self.assertLessEqual(len(embed["fields"]), 12)
        for field in embed["fields"]:
            self.assertLessEqual(len(field["name"]), 256)
            self.assertLessEqual(len(field["value"]), 1024)

    def test_gpu_tgp_and_vram_are_included_with_the_gpu_spec(self):
        product = dict(
            self.product,
            specs={
                "cpu": "Intel Core i7-14650HX",
                "gpu": "NVIDIA GeForce RTX 5050 Laptop GPU, Up to 115W (100W+15W), 8GB GDDR7",
                "ram": "16GB DDR5-5600",
                "storage": "1TB PCIe 4.0 NVMe SSD",
                "display": "16-inch WUXGA 165Hz IPS-level display",
            },
        )
        embed = make_product_embed(product, {"availability": "available"}, self.now)
        fields = {field["name"]: field["value"] for field in embed["fields"]}
        self.assertIn("Up to 115W", fields["🎮 GPU"])
        self.assertIn("8GB GDDR7", fields["🎮 GPU"])


if __name__ == "__main__":
    unittest.main()
