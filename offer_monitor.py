#!/usr/bin/env python3
"""Track public ASUS and bank promotions without inventing coupon codes."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

OFFERS_FILE = Path("data/offers.json")
USER_AGENT = (
    "Mozilla/5.0 (compatible; ASUSOutletTracker/0.3; "
    "+https://github.com/MagneticHydra/asus-outlet-tracker)"
)
SOURCE_PAGES = (
    {
        "id": "asus_store",
        "name": "ASUS Official Store",
        "url": "https://www.asus.com/in/store/",
    },
    {
        "id": "asus_refurbished",
        "name": "ASUS Refurbished Offers",
        "url": "https://www.asus.com/in/microsite/promo/refurbished-offers.html",
    },
    {
        "id": "hdfc_asus",
        "name": "HDFC Bank ASUS Offers",
        "url": "https://www.hdfc.bank.in/ps/offers/electronics/asus",
    },
)
OFFER_TAGS = ("a", "p", "li", "h2", "h3", "h4")
OFFER_TERMS = (
    "offer", "deal", "coupon", "promo code", "cashback", "emi",
    "discount", "free", "redeem", "goodies", "save", "refurbished",
    "instant", "benefit",
)
VALUE_TERMS = (
    "cashback", "coupon", "promo code", "emi", "discount", "free",
    "goodies", "instant", "worth",
)
MONEY_RE = re.compile(r"(?:₹|rs\.?\s*)\s*[\d,]+", re.I)
PERCENT_RE = re.compile(r"\b\d{1,2}\s?%")
VALID_UNTIL_RE = re.compile(
    r"\bvalid\s+till\s*:?\s*(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})",
    re.I,
)
COUPON_CODE_PATTERNS = (
    re.compile(r"\b(?:coupon|promo)\s+code\s*[:\-]\s*([A-Z0-9][A-Z0-9_-]{3,24})\b", re.I),
    re.compile(r"\buse\s+code\s+([A-Z0-9][A-Z0-9_-]{3,24})\b", re.I),
)


def clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def normalized_text(value: str) -> str:
    return re.sub(r"[^a-z0-9₹%]+", " ", clean_text(value).lower()).strip()


def offer_id(source_id: str, text: str) -> str:
    raw = f"{source_id}|{normalized_text(text)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def extract_coupon_code(text: str) -> str | None:
    for pattern in COUPON_CODE_PATTERNS:
        match = pattern.search(text or "")
        if match:
            return match.group(1).upper()
    return None


def extract_valid_until(text: str) -> str | None:
    match = VALID_UNTIL_RE.search(text or "")
    if not match:
        return None
    for pattern in ("%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(match.group(1), pattern).date().isoformat()
        except ValueError:
            continue
    return None


def infer_scope(source_id: str, text: str) -> tuple[str, list[str], str]:
    value = text.lower()
    if re.search(r"\bany\s+refurbished\s+laptop\b", value):
        return (
            "all_refurbished",
            [],
            "The public offer text explicitly says it applies with any refurbished laptop. Check its terms before purchase.",
        )
    if source_id == "asus_refurbished":
        return (
            "refurbished_models",
            [],
            "Listed on ASUS's refurbished-offers page. Check the selected model and registration terms.",
        )
    families = []
    for family in ("vivobook", "zenbook", "tuf", "rog"):
        if family in value:
            families.append(family)
    model_codes = re.findall(r"\b[A-Z]{2,5}\d{2,5}[A-Z0-9]{0,6}\b", text)
    if model_codes:
        return (
            "model_specific",
            sorted(set(model_codes)),
            "Model-specific offer. Match the exact model code and verify refurbished eligibility.",
        )
    if families:
        return (
            "asus_families",
            families,
            "The offer names these ASUS product families. Refurbished-outlet eligibility is not confirmed.",
        )
    if source_id == "hdfc_asus" or re.search(r"\b(?:laptops|notebooks)\b", value):
        return (
            "asus_notebooks",
            [],
            "ASUS notebook/payment offer. Refurbished-outlet eligibility is not confirmed; check the terms before purchase.",
        )
    return (
        "general",
        [],
        "General ASUS promotion. Check the official terms for product and refurbished eligibility.",
    )


def classify_offer(source_id: str, text: str) -> str:
    value = text.lower()
    if "coupon" in value or "promo code" in value:
        return "coupon"
    if "cashback" in value or "bank" in value or source_id == "hdfc_asus":
        return "bank_offer"
    if "emi" in value:
        return "emi"
    if "refurbished" in value or source_id == "asus_refurbished":
        return "refurbished_offer"
    return "promotion"


def parse_offer_candidates(html: str | bytes, source: dict) -> list[dict]:
    """Extract only concrete promotion cards, not navigation or finance calculators."""
    soup = BeautifulSoup(html or "", "html.parser")
    source_id = source.get("id")
    if source_id == "asus_store":
        nodes = soup.find_all("a", href=True)
    elif source_id == "asus_refurbished":
        nodes = soup.find_all("li")
    elif source_id == "hdfc_asus":
        nodes = soup.find_all(["h2", "h3"])
    else:
        nodes = []

    found: dict[str, dict] = {}
    for node in nodes:
        title = clean_text(" ".join(node.stripped_strings))
        if source_id == "hdfc_asus" and node.parent:
            parent_text = clean_text(" ".join(node.parent.stripped_strings))
            if 20 <= len(parent_text) <= 600:
                title = parent_text
        image_alt = clean_text(" ".join(
            image.get("alt", "") for image in node.find_all("img")
        ))
        if image_alt and image_alt.lower() not in title.lower():
            title = clean_text(f"{title} {image_alt}")
        if len(title) < 20 or len(title) > 600:
            continue

        lowered = title.lower()
        # A specific amount/percentage or an explicitly published code is
        # required. Words like "EMI" alone are not enough to identify an offer.
        has_concrete_value = bool(
            MONEY_RE.search(title)
            or PERCENT_RE.search(title)
            or extract_coupon_code(title)
        )
        if not has_concrete_value:
            continue

        if source_id == "hdfc_asus":
            if "asus" not in lowered:
                continue
            if not re.search(r"\b(cashback|instant discount|discount|no cost emi)\b", lowered):
                continue
        elif source_id == "asus_store":
            if not re.search(
                r"\b(offer|deal|redeem|cashback|discount|refurbished|no cost emi|free)\b",
                lowered,
            ):
                continue
        elif source_id == "asus_refurbished":
            if not re.search(r"\b(goodies|warranty|offer|refurbish)\b", lowered):
                continue

        identifier = offer_id(source_id, title)
        scope, matches, eligibility = infer_scope(source_id, title)
        found[identifier] = {
            "id": identifier,
            "source_id": source_id,
            "source_name": source["name"],
            "title": title[:256],
            "details": title[:600],
            "source_url": source["url"],
            "kind": classify_offer(source_id, title),
            "scope": scope,
            "match_terms": matches,
            "eligibility_note": eligibility,
            "coupon_code": extract_coupon_code(title),
            "valid_until": extract_valid_until(title),
        }

    return sorted(found.values(), key=lambda item: item["title"].lower())

def load_store(path: Path = OFFERS_FILE) -> dict:
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Could not safely read offer history: {exc}") from exc
    if not isinstance(value, dict) or not isinstance(value.get("offers", {}), dict):
        raise RuntimeError("Offer history has an invalid structure; refusing to overwrite it.")
    return value


def update_offer_store(
    previous: dict,
    candidates_by_source: dict[str, list[dict]],
    checked_at: str,
) -> dict:
    """Update known offers; require two successful non-empty source reads to retire one."""
    offers = {
        key: dict(value)
        for key, value in (previous.get("offers") or {}).items()
        if isinstance(value, dict)
    }
    initialized_before = bool(previous.get("baseline_initialized"))

    for source_id, candidates in candidates_by_source.items():
        # An empty parse can mean a dynamic page or selector change. Preserve that
        # source's previous offers rather than treating a parser miss as expiry.
        if not candidates:
            continue

        seen = set()
        for candidate in candidates:
            key = candidate["id"]
            seen.add(key)
            record = dict(offers.get(key, {}))
            record.update(candidate)
            record.setdefault("first_seen_at", checked_at)
            record["last_seen_at"] = checked_at
            record["missed_checks"] = 0
            record["active"] = True
            record["removed_at"] = None
            valid_until = record.get("valid_until")
            if valid_until:
                try:
                    expires = datetime.fromisoformat(valid_until).date()
                    record["active"] = expires >= datetime.now(timezone.utc).date()
                except ValueError:
                    record["active"] = True
            offers[key] = record

        for key, record in list(offers.items()):
            if record.get("source_id") != source_id or key in seen or not record.get("active", True):
                continue
            record["missed_checks"] = int(record.get("missed_checks", 0) or 0) + 1
            if record["missed_checks"] >= 2:
                record["active"] = False
                record["removed_at"] = checked_at
            offers[key] = record

    return {
        "checked_at": checked_at,
        "baseline_initialized": True,
        "initial_baseline": not initialized_before,
        "offers": offers,
    }


def main() -> None:
    previous = load_store()
    candidates_by_source = {}

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-IN,en;q=0.9",
    }
    for source in SOURCE_PAGES:
        try:
            response = requests.get(source["url"], headers=headers, timeout=25)
            response.raise_for_status()
            # Let BeautifulSoup inspect the original bytes and HTML charset. This
            # avoids rupee-symbol mojibake caused by requests' fallback decoding.
            candidates = parse_offer_candidates(response.content, source)
            candidates_by_source[source["id"]] = candidates
            if candidates:
                print(f"{source['name']}: parsed {len(candidates)} public offer(s).")
            else:
                print(
                    f"{source['name']}: no offer blocks parsed; preserving its previous records.",
                )
        except requests.RequestException as exc:
            print(f"{source['name']}: fetch failed; preserving previous records ({exc}).")

    result = update_offer_store(
        previous,
        candidates_by_source,
        datetime.now(timezone.utc).isoformat(),
    )
    OFFERS_FILE.parent.mkdir(exist_ok=True)
    OFFERS_FILE.write_text(
        json.dumps(result, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    active = sum(1 for item in result["offers"].values() if item.get("active"))
    inactive = len(result["offers"]) - active
    print(f"Offer monitor saved {active} active and {inactive} retired offer(s).")
    print("Only publicly visible source text is tracked; private checkout/email codes are not guessed.")


if __name__ == "__main__":
    main()
