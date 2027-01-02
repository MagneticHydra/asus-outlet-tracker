import unittest
from datetime import datetime

from product_details import (
    parse_asus_public_spec_page,
    parse_rog_public_spec_page,
    parse_official_product_page,
    official_product_page_candidates,
    public_spec_url,
    public_where_to_buy_url,
    has_exact_rog_part_config,
    extract_model_number,
    extract_specs_from_text,
    public_page_lines,
    values_for_public_field,
    verified_public_specs,
    verified_official_specs,
    verified_exact_sku_specs,
    exact_sku_reference,
    display_attributes_from_text,
    should_fetch_page,
    should_fetch_public_page,
)


class ExactSkuStoreFallbackTests(unittest.TestCase):
    def test_standard_store_page_matches_refurbished_base_part_and_exact_model(self):
        html = """
        <html><body>
          <h1>ASUS Vivobook Go 15 E1504FA-BQ5489WS</h1>
          <div>Model Number - E1504FA-BQ5489WS</div>
          <div>Part Number - 90NB0ZR1-M07NA0</div>
          <div>Processor： AMD Ryzen 3 30 Processor 2.4GHz</div>
          <div>Graphics： AMD Radeon Graphics</div>
          <div>Display： 15.6 inch FHD, 60Hz, 250nits</div>
          <div>Memory： 8GB LPDDR5 on board RAM</div>
          <div>Storage： 256GB M.2 NVMe PCIe SSD</div>
        </body></html>
        """
        specs, benefit = parse_official_product_page(
            html,
            "90NB0ZR1-M07NA0-RF",
            "E1504FA-BQ5489WS",
        )
        self.assertIn("Ryzen 3 30", specs["cpu"])
        self.assertIn("Radeon", specs["gpu"])
        self.assertIn("8GB LPDDR5", specs["ram"])
        self.assertIn("256GB", specs["storage"])
        self.assertIn("FHD", specs["display"])
        self.assertIsNone(benefit)

    def test_store_candidates_include_standard_and_rog_mirror_urls(self):
        candidates = official_product_page_candidates(
            "https://in.store.asus.com/asus-vivobook-go-15-e1504fa-bq5489ws-amd-ryzen-student-laptop-refurbished-laptop.html"
        )
        self.assertEqual(
            candidates,
            [
                "https://in.store.asus.com/asus-vivobook-go-15-e1504fa-bq5489ws-amd-ryzen-student-laptop-refurbished-laptop.html",
                "https://in.store.asus.com/rog/asus-vivobook-go-15-e1504fa-bq5489ws-amd-ryzen-student-laptop-refurbished-laptop.html",
                "https://in.store.asus.com/asus-vivobook-go-15-e1504fa-bq5489ws-amd-ryzen-student-laptop.html",
                "https://in.store.asus.com/rog/asus-vivobook-go-15-e1504fa-bq5489ws-amd-ryzen-student-laptop.html",
            ],
        )

    def test_public_where_to_buy_url_is_derived_for_every_mapped_family(self):
        self.assertEqual(
            public_where_to_buy_url("E1504FA-BQ5489WS"),
            "https://www.asus.com/in/laptops/for-home/vivobook/vivobook-go-15-oled-e1504f/where-to-buy/",
        )
        self.assertEqual(
            public_where_to_buy_url("X1504VAP-IN006WS"),
            "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-15-x1504/where-to-buy/",
        )


    def test_catalog_indexed_store_page_is_first_exact_sku_candidate(self):
        candidates = official_product_page_candidates(
            "https://in.store.asus.com/asus-zenbook-pro-duo-15-oled-ux582zm-h901ws-refurbished-laptop.html",
            "90NB0VR1-M00170-RF",
        )
        self.assertEqual(
            candidates[0],
            "https://in.store.asus.com/rog/catalog/product/view/id/11488",
        )

    def test_s3407va_uses_exact_asus_model_family_page_and_where_to_buy(self):
        product = {"part_number": "90NB1681-M00650-RF"}
        self.assertEqual(
            public_spec_url(product, "S3407VA-LY075WS"),
            "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-s14-s3407/techspec/",
        )
        self.assertEqual(
            public_where_to_buy_url("S3407VA-LY075WS"),
            "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-s14-s3407/where-to-buy/",
        )

    def test_g635lx_uses_exact_part_config_and_rog_where_to_buy(self):
        product = {"part_number": "90NR0L81-M00710-RF"}
        spec_url = public_spec_url(product, "G635LX-RW158WS")
        self.assertEqual(
            spec_url,
            "https://rog.asus.com/laptops/rog-strix/rog-strix-scar-16-2025/spec/?config=90NR0L81-M00710",
        )
        self.assertTrue(has_exact_rog_part_config(product, "G635LX-RW158WS", spec_url))
        self.assertFalse(
            has_exact_rog_part_config(
                product,
                "G635LX-RW158WS",
                spec_url.replace("90NR0L81-M00710", "90NR0L81-M00000"),
            )
        )
        self.assertEqual(
            public_where_to_buy_url("G635LX-RW158WS"),
            "https://rog.asus.com/laptops/rog-strix/rog-strix-scar-16-2025/wtb/",
        )


class ExactSkuReferenceFallbackTests(unittest.TestCase):
    def test_exact_part_and_full_model_unlocks_official_sku_specs(self):
        product = {"part_number": "90NB0ZR1-M07NA0-RF"}
        specs = verified_exact_sku_specs(product, "E1504FA-BQ5489WS")
        self.assertEqual(specs["ram"], "8GB LPDDR5 onboard")
        self.assertEqual(specs["storage"], "256GB M.2 NVMe PCIe SSD")
        self.assertIsNotNone(exact_sku_reference(product, "E1504FA-BQ5489WS"))

    def test_part_number_with_wrong_model_does_not_unlock_specs(self):
        product = {"part_number": "90NB0ZR1-M07NA0-RF"}
        self.assertEqual(verified_exact_sku_specs(product, "E1504FA-BQ2117WS"), {})
        self.assertIsNone(exact_sku_reference(product, "E1504FA-BQ2117WS"))

    def test_model_can_be_recovered_from_listing_description(self):
        model = extract_model_number(
            "Hot Pick",
            "https://www.asus.com/in/deals/clearance/",
            "Refurbished Devices ASUS Vivobook S14 M3407KA-SF044WS; Part Number: 90NB16P1-M00250-RF",
        )
        self.assertEqual(model, "M3407KA-SF044WS")


class AsusPublicSpecPageTests(unittest.TestCase):
    def test_model_column_is_selected_by_exact_family(self):
        html = """
        <html><body>
        <div>Model</div>
        <div>UX3407QA</div>
        <div>UX3407RA</div>
        <div>Color</div>
        <div>Processor</div>
        <div>Snapdragon X X1 26 100 Processor (8 cores)</div>
        <div>Snapdragon X Elite X1E 78 100 Processor (12 cores)</div>
        <div>Graphics</div>
        <div>Qualcomm Adreno GPU</div>
        <div>Qualcomm Adreno GPU</div>
        <div>Memory</div>
        <div>16GB LPDDR5X on board</div>
        <div>16GB LPDDR5X on board</div>
        <div>Storage</div>
        <div>512GB M.2 NVMe PCIe 4.0 SSD</div>
        <div>512GB M.2 NVMe PCIe 4.0 SSD</div>
        </body></html>
        """
        lines = public_page_lines(html)
        self.assertEqual(
            values_for_public_field(lines, "Processor", 0),
            [
                "Snapdragon X X1 26 100 Processor (8 cores)",
                "Snapdragon X Elite X1E 78 100 Processor (12 cores)",
            ],
        )
        specs = parse_asus_public_spec_page(html, "UX3407RA-QD054WS")
        self.assertIn("Snapdragon", specs["cpu"])
        self.assertEqual(specs["ram"], "16GB LPDDR5X on board")
        self.assertEqual(specs["storage"], "512GB M.2 NVMe PCIe 4.0 SSD")

    def test_ambiguous_memory_options_are_not_guessed(self):
        html = """
        <html><body>
        <div>Model</div><div>X1607QA</div><div>Color</div>
        <div>Processor</div><div>Snapdragon X X1 26 100 Processor</div>
        <div>Graphics</div><div>Qualcomm Adreno GPU</div>
        <div>Memory</div>
        <div>8GB LPDDR5X on board</div>
        <div>Max Total system memory up to:8GB</div>
        <div>16GB LPDDR5X on board</div>
        <div>Storage</div><div>512GB M.2 NVMe PCIe 4.0 SSD</div>
        </body></html>
        """
        specs = parse_asus_public_spec_page(html, "X1607QA-MB050WS")
        self.assertIn("cpu", specs)
        self.assertIn("gpu", specs)
        self.assertNotIn("ram", specs)

    def test_wrong_model_family_is_rejected(self):
        html = """
        <html><body><div>Model</div><div>X1607QA</div>
        <div>Processor</div><div>Snapdragon X Processor</div></body></html>
        """
        with self.assertRaisesRegex(ValueError, "expected model variant"):
            parse_asus_public_spec_page(html, "X1407QA-LY088WS")


class RogPublicSpecPageTests(unittest.TestCase):
    def test_exact_model_card_is_parsed_without_bleeding_into_next_model(self):
        html = """
        <html><body>
        <div>G614PH-RV073WS</div>
        <div>Where to buy</div><div>Windows 11 Home</div>
        <div>AMD Ryzen 9 8940HX Processor</div>
        <div>NVIDIA ® GeForce RTX ™ 5050 Laptop GPU</div>
        <div>16GB DDR5-5200 SO-DIMM</div>
        <div>1TB PCIe 4.0 NVMe M.2 SSD</div>
        <div>G614PM-TS219WS</div>
        <div>Intel Core Ultra 9 processor</div>
        <div>NVIDIA GeForce RTX 5090 Laptop GPU</div>
        <div>64GB DDR5 RAM</div>
        </body></html>
        """
        specs = parse_rog_public_spec_page(html, "G614PH-RV073WS")
        self.assertIn("8940HX", specs["cpu"])
        self.assertIn("RTX 5050", specs["gpu"])
        self.assertIn("16GB DDR5", specs["ram"])
        self.assertNotIn("5090", specs["gpu"])

    def test_rog_model_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "exact model number"):
            parse_rog_public_spec_page("<div>G614PM-TS219WS</div>", "G614PH-RV073WS")


class PublicSpecUrlTests(unittest.TestCase):
    def test_rog_config_uses_base_asus_part_number_without_refurb_suffix(self):
        product = {"part_number": "90NR0KX7-M00330-RF"}
        url = public_spec_url(product, "G614PH-RV073WS")
        self.assertEqual(
            url,
            "https://rog.asus.com/in/laptops/rog-strix/rog-strix-g16-2025-g614/spec/?config=90NR0KX7-M00330",
        )

    def test_zephyrus_g14_uses_its_exact_refurb_part_base_as_config(self):
        product = {"part_number": "90NR0M53-M00680-RF"}
        url = public_spec_url(product, "GA403WR-QS123WS")
        self.assertEqual(
            url,
            "https://rog.asus.com/laptops/rog-zephyrus/rog-zephyrus-g14-2025/spec/?config=90NR0M53-M00680",
        )




class PublicParserRefreshTests(unittest.TestCase):
    def test_old_public_cache_is_retried_after_parser_upgrade(self):
        now = datetime.fromisoformat("2027-01-02T06:00:00+00:00")
        cached = {
            "public_parser_version": 2,
            "public_verified_model": "E1504FA-BQ5489WS",
            "public_verified_part_number": "90NB0ZR1-M07NA0-RF",
            "public_fetched_at": "2027-01-01T06:00:00+00:00",
            "public_specs": {"display": "FHD"},
        }
        self.assertTrue(
            should_fetch_public_page(
                cached, "E1504FA-BQ5489WS", now, "90NB0ZR1-M07NA0-RF"
            )
        )

    def test_incomplete_public_cache_retries_after_failure_cooldown(self):
        now = datetime.fromisoformat("2027-01-02T08:00:00+00:00")
        cached = {
            "public_parser_version": 3,
            "public_verified_model": "E1504FA-BQ5489WS",
            "public_verified_part_number": "90NB0ZR1-M07NA0-RF",
            "public_fetched_at": "2027-01-01T06:00:00+00:00",
            "public_last_attempt_at": "2027-01-02T01:00:00+00:00",
            "public_specs": {"display": "FHD", "gpu": "Radeon Graphics"},
        }
        self.assertTrue(
            should_fetch_public_page(
                cached, "E1504FA-BQ5489WS", now, "90NB0ZR1-M07NA0-RF"
            )
        )
        cached["public_last_attempt_at"] = "2027-01-02T07:30:00+00:00"
        self.assertFalse(
            should_fetch_public_page(
                cached, "E1504FA-BQ5489WS", now, "90NB0ZR1-M07NA0-RF"
            )
        )

    def test_complete_public_cache_waits_for_normal_refresh(self):
        now = datetime.fromisoformat("2027-01-02T08:00:00+00:00")
        cached = {
            "public_parser_version": 3,
            "public_verified_model": "E1504FA-BQ5489WS",
            "public_verified_part_number": "90NB0ZR1-M07NA0-RF",
            "public_fetched_at": "2027-01-01T06:00:00+00:00",
            "public_specs": {
                "cpu": "AMD Ryzen 3", "gpu": "AMD Radeon Graphics",
                "ram": "8GB LPDDR5", "storage": "256GB SSD", "display": "FHD",
            },
        }
        self.assertFalse(
            should_fetch_public_page(
                cached, "E1504FA-BQ5489WS", now, "90NB0ZR1-M07NA0-RF"
            )
        )


class CachedSpecGuardTests(unittest.TestCase):
    def test_public_specs_are_reused_only_for_the_same_full_model(self):
        cached = {
            "public_verified_model": "X1607QA-MB050WS",
            "public_specs": {"cpu": "Snapdragon X"},
        }
        self.assertEqual(
            verified_public_specs(cached, "X1607QA-MB050WS"),
            {"cpu": "Snapdragon X"},
        )
        self.assertEqual(verified_public_specs(cached, "X1607QA-OTHER"), {})

    def test_refurbished_specs_require_matching_part_and_model(self):
        cached = {
            "verified_part_number": "90NB17T2-M000D0-RF",
            "verified_model_number": "X1504VAP-IN011WS",
            "official_specs": {"cpu": "Intel Core 5 120U"},
        }
        self.assertEqual(
            verified_official_specs(cached, "90NB17T2-M000D0-RF", "X1504VAP-IN011WS"),
            {"cpu": "Intel Core 5 120U"},
        )
        self.assertEqual(
            verified_official_specs(cached, "90NB17T2-M000D0-RF", "X1504VAP-IN012WS"),
            {},
        )
        self.assertEqual(
            verified_official_specs(cached, "90NB17T2-M000E0-RF", "X1504VAP-IN011WS"),
            {},
        )

    def test_refurbished_page_cache_is_refreshed_when_model_changes(self):
        now = datetime.fromisoformat("2026-12-23T18:00:00+00:00")
        cached = {
            "source_url": "https://in.store.asus.com/example.html",
            "official_parser_version": 3,
            "verified_part_number": "90NB17T2-M000D0-RF",
            "verified_model_number": "X1504VAP-IN011WS",
            "fetched_at": "2026-12-23T17:59:00+00:00",
            "official_specs": {
                "cpu": "Intel Core 5 120U", "gpu": "Intel Graphics",
                "ram": "16GB DDR5", "storage": "512GB SSD", "display": "FHD",
            },
        }
        self.assertFalse(should_fetch_page(
            cached,
            "https://in.store.asus.com/example.html",
            "90NB17T2-M000D0-RF",
            "X1504VAP-IN011WS",
            now,
        ))
        self.assertTrue(should_fetch_page(
            cached,
            "https://in.store.asus.com/example.html",
            "90NB17T2-M000D0-RF",
            "X1504VAP-IN012WS",
            now,
        ))


class ModelNumberAndCopyParsingTests(unittest.TestCase):

    def test_gpu_parser_accepts_official_trademark_spacing(self):
        specs = extract_specs_from_text("NVIDIA ® GeForce RTX ™ 5050 Laptop GPU")
        self.assertIn("RTX", specs.get("gpu", ""))
        self.assertIn("5050", specs.get("gpu", ""))

    def test_model_code_can_be_recovered_from_product_url(self):
        self.assertEqual(
            extract_model_number(
                "ASUS Vivobook 15 refurbished",
                "https://in.store.asus.com/asus-vivobook-15-x1504vap-in011ws-refurbished-laptop.html",
            ),
            "X1504VAP-IN011WS",
        )

    def test_refurbishment_part_number_is_not_mistaken_for_model_number(self):
        self.assertIsNone(extract_model_number(
            "ASUS Vivobook 15",
            "https://in.store.asus.com/product-90NB17T2-M000D0-RF.html",
        ))

    def test_explicit_cpu_gpu_and_ram_copy_is_extracted(self):
        specs = extract_specs_from_text(
            "Intel® Core™ 5 Processor 120U, Intel® Graphics, "
            "8GB DDR5 on board RAM, 512GB M.2 NVMe PCIe 4.0 SSD"
        )
        self.assertIn("120U", specs.get("cpu", ""))
        self.assertIn("Intel", specs.get("gpu", ""))
        self.assertIn("8GB DDR5", specs.get("ram", ""))
        self.assertIn("512GB", specs.get("storage", ""))


    def test_exact_outlet_fallback_requires_model_and_refurb_part_number(self):
        from product_details import verify_outlet_sku_identity

        class FakeResponse:
            url = "https://www.asus.com/in/deals/outlet/"
            text = """<html><body><article>
                <a href="https://in.store.asus.com/example.html">ASUS Vivobook 15 X1504VAP-IN006WS (Refurbished Laptop)</a>
                <div>Part Number: 90NB17T1-M00080-RF</div>
            </article></body></html>"""
            def raise_for_status(self):
                return None

        class FakeSession:
            def get(self, *args, **kwargs):
                return FakeResponse()

        cache = {}
        product = {
            "name": "ASUS Vivobook 15 X1504VAP-IN006WS (Refurbished Laptop)",
            "part_number": "90NB17T1-M00080-RF",
        }
        self.assertTrue(
            verify_outlet_sku_identity(
                product, "X1504VAP-IN006WS", FakeSession(), cache
            )
        )
        wrong_part = dict(product, part_number="90NB17T1-WRONG-RF")
        self.assertFalse(
            verify_outlet_sku_identity(
                wrong_part, "X1504VAP-IN006WS", FakeSession(), cache
            )
        )

    def test_public_specs_are_not_reused_without_the_matching_refurb_part(self):
        from product_details import verified_public_specs

        cached = {
            "public_verified_model": "X1504VAP-IN006WS",
            "public_verified_part_number": "90NB17T1-M00080-RF",
            "public_sku_identity_verified": True,
            "public_specs": {"cpu": "Intel Core 3 100U"},
        }
        self.assertEqual(
            verified_public_specs(cached, "X1504VAP-IN006WS", "90NB17T1-M00080-RF"),
            {"cpu": "Intel Core 3 100U"},
        )
        self.assertEqual(
            verified_public_specs(cached, "X1504VAP-IN006WS", "WRONG-PART-RF"),
            {},
        )


    def test_where_to_buy_fallback_requires_exact_model_and_part_pair(self):
        from product_details import parse_asus_where_to_buy_specs

        html = """<html><body><table><tr>
            <td>X1504VAP-IN006WS (90NB17T1-M00080)</td>
            <td>Operating System: Windows 11 Home</td>
            <td>Processor: Intel Core 3 Processor 100U (6 cores, 8 Threads)</td>
            <td>Graphics: Intel Graphics</td>
            <td>Display: 15.6-inch FHD, 60Hz, anti-glare</td>
        </tr><tr>
            <td>X1504VAP-IN009WS (90NB17T1-M000B0)</td>
            <td>Processor: Intel Core 5 Processor 120U</td>
        </tr></table></body></html>"""
        specs = parse_asus_where_to_buy_specs(
            html, "X1504VAP-IN006WS", "90NB17T1-M00080-RF"
        )
        self.assertIn("Core 3 Processor 100U", specs["cpu"])
        self.assertEqual(specs["gpu"], "Intel Graphics")
        self.assertIn("60Hz", specs["display"])
        with self.assertRaisesRegex(ValueError, "exact model and refurbished part-number pair"):
            parse_asus_where_to_buy_specs(
                html, "X1504VAP-IN006WS", "90NB17T1-WRONG-RF"
            )

    def test_display_metadata_extracts_only_explicit_asus_values(self):
        display = (
            "40.64cm (16), WUXGA, sRGB:100.00%, NTSC:72.00%, "
            "Adobe:75.35%, Refresh Rate:144Hz"
        )
        self.assertEqual(
            display_attributes_from_text(display),
            {
                "color_gamut": "sRGB: 100.00%; NTSC: 72.00%; Adobe RGB: 75.35%",
                "refresh_rate": "144 Hz",
            },
        )

    def test_display_metadata_does_not_invent_missing_gamut_values(self):
        self.assertEqual(
            display_attributes_from_text("15.6 FHD, Refresh Rate:60Hz, anti-glare"),
            {"refresh_rate": "60 Hz"},
        )
        self.assertEqual(
            display_attributes_from_text("15.6 FHD anti-glare display"),
            {},
        )


if __name__ == "__main__":
    unittest.main()
