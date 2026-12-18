import unittest
from datetime import datetime, timezone

from offer_monitor import (
    extract_coupon_code,
    extract_valid_until,
    infer_scope,
    parse_offer_candidates,
    update_offer_store,
)


class OfferParsingTests(unittest.TestCase):
    def test_parses_refurbished_laptop_offer_once(self):
        html = """
        <html><body>
          <a href="https://asuspromo.in/mw203">Seasonal Deal Get ASUS MW203 Mouse worth ₹3990 at ₹499
          when you purchase any Refurbished Laptop!</a>
          <p>Seasonal Deal Get ASUS MW203 Mouse worth ₹3990 at ₹499
          when you purchase any Refurbished Laptop!</p>
        </body></html>
        """
        source = {
            "id": "asus_store",
            "name": "ASUS Official Store",
            "url": "https://www.asus.com/in/store/",
        }
        offers = parse_offer_candidates(html, source)
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0]["scope"], "all_refurbished")
        self.assertEqual(offers[0]["kind"], "refurbished_offer")

    def test_hdfc_parser_keeps_only_real_asus_cashback_offer(self):
        html = """
        <html><body>
          <div>
            <h2>Get up to Rs 3,000 Instant Cashback on ASUS Laptops</h2>
            <p>ALL CREDIT/DEBIT CARDS (EXCEPT CO-BRANDED)</p>
            <p>Valid till: 31 Dec 2026</p>
          </div>
          <div><h2>Car Loan EMI Calculator</h2></div>
          <div><h2>Credit Card EMI Calculator</h2></div>
          <div><h2>Why wait? Shop Now and Pay the EasyEMI Way</h2></div>
        </body></html>
        """
        source = {
            "id": "hdfc_asus",
            "name": "HDFC Bank ASUS Offers",
            "url": "https://www.hdfc.bank.in/ps/offers/electronics/asus",
        }
        offers = parse_offer_candidates(html, source)
        self.assertEqual(len(offers), 1)
        self.assertIn("Rs 3,000", offers[0]["title"])
        self.assertEqual(offers[0]["scope"], "asus_notebooks")
        self.assertEqual(offers[0]["valid_until"], "2026-12-31")

    def test_refurbished_page_ignores_form_instructions_without_a_specific_benefit(self):
        html = """
        <ul>
          <li>Goodies: Get an exclusive watch at ₹499/-</li>
          <li>You can choose either one of the goodies or both for the purchase</li>
          <li>Offers will not be applicable on bulk purchases.</li>
        </ul>
        """
        source = {
            "id": "asus_refurbished",
            "name": "ASUS Refurbished Offers",
            "url": "https://www.asus.com/in/microsite/promo/refurbished-offers.html",
        }
        offers = parse_offer_candidates(html, source)
        self.assertEqual(len(offers), 1)
        self.assertIn("₹499", offers[0]["title"])
        self.assertEqual(offers[0]["scope"], "refurbished_models")

    def test_classifies_bank_notebook_offer_as_unconfirmed_for_refurbished(self):
        scope, matches, note = infer_scope(
            "hdfc_asus", "Get up to Rs 3,000 Instant Cashback on ASUS Laptops"
        )
        self.assertEqual(scope, "asus_notebooks")
        self.assertEqual(matches, [])
        self.assertIn("eligibility is not confirmed", note.lower())

    def test_detects_only_explicit_coupon_codes(self):
        self.assertEqual(extract_coupon_code("Use code SAVE10 at checkout"), "SAVE10")
        self.assertEqual(extract_coupon_code("Apply coupon code: ASUS500"), "ASUS500")
        self.assertIsNone(extract_coupon_code("Enter the coupon code exactly as received"))

    def test_extracts_valid_until_date(self):
        self.assertEqual(
            extract_valid_until("Valid till: 31 Dec 2026"),
            "2026-12-31",
        )

    def test_ordinary_price_without_offer_language_is_ignored(self):
        html = "<div><p>ASUS laptop ₹49,990</p></div>"
        source = {
            "id": "asus_store",
            "name": "ASUS Official Store",
            "url": "https://www.asus.com/in/store/",
        }
        self.assertEqual(parse_offer_candidates(html, source), [])


class OfferStateTests(unittest.TestCase):
    def setUp(self):
        self.checked = "2026-12-18T17:00:00+00:00"
        self.source_url = "https://www.asus.com/in/store/"
        self.offer_a = {
            "id": "offer-a",
            "source_id": "asus_store",
            "source_name": "ASUS Official Store",
            "title": "ASUS Refurbished Laptop offer ₹499",
            "details": "ASUS Refurbished Laptop offer ₹499",
            "source_url": self.source_url,
            "kind": "refurbished_offer",
            "scope": "all_refurbished",
            "match_terms": [],
            "eligibility_note": "Applies to refurbished laptops.",
            "coupon_code": None,
            "valid_until": None,
        }
        self.offer_b = dict(
            self.offer_a,
            id="offer-b",
            title="ASUS notebook cashback ₹3000",
            details="ASUS notebook cashback ₹3000",
            kind="bank_offer",
            scope="asus_notebooks",
        )

    def test_initial_run_marks_baseline_without_claiming_private_codes(self):
        state = update_offer_store({}, {"asus_store": [self.offer_a]}, self.checked)
        self.assertTrue(state["initial_baseline"])
        self.assertTrue(state["offers"]["offer-a"]["active"])
        self.assertIsNone(state["offers"]["offer-a"]["coupon_code"])

    def test_new_run_clears_initial_baseline_marker(self):
        previous = update_offer_store({}, {"asus_store": [self.offer_a]}, self.checked)
        later = update_offer_store(
            previous,
            {"asus_store": [self.offer_a]},
            "2026-12-18T17:15:00+00:00",
        )
        self.assertFalse(later["initial_baseline"])

    def test_offer_is_retired_only_after_two_successful_parses(self):
        previous = update_offer_store({}, {"asus_store": [self.offer_a]}, self.checked)
        first = update_offer_store(
            previous,
            {"asus_store": [self.offer_b]},
            "2026-12-18T17:15:00+00:00",
        )
        self.assertTrue(first["offers"]["offer-a"]["active"])
        self.assertEqual(first["offers"]["offer-a"]["missed_checks"], 1)

        second = update_offer_store(
            first,
            {"asus_store": [self.offer_b]},
            "2026-12-18T17:30:00+00:00",
        )
        self.assertFalse(second["offers"]["offer-a"]["active"])
        self.assertEqual(second["offers"]["offer-a"]["missed_checks"], 2)

    def test_empty_parse_preserves_previous_offers(self):
        previous = update_offer_store({}, {"asus_store": [self.offer_a]}, self.checked)
        later = update_offer_store(
            previous,
            {"asus_store": []},
            "2026-12-18T17:15:00+00:00",
        )
        self.assertTrue(later["offers"]["offer-a"]["active"])
        self.assertEqual(later["offers"]["offer-a"]["missed_checks"], 0)


if __name__ == "__main__":
    unittest.main()
