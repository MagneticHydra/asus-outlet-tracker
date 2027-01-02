#!/usr/bin/env python3
"""ASUS India refurbished outlet scraper with persistent change detection."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

DEFAULT_URL = "https://www.asus.com/in/deals/outlet/"
OUT_DIR = Path("data")
HISTORY_FILE = OUT_DIR / "history.json"
LATEST_FILE = OUT_DIR / "latest.json"
EVENTS_FILE = OUT_DIR / "events.json"
PRICE_HISTORY_FILE = OUT_DIR / "price_history.json"
PRODUCT_LINK_HOSTS = ("asus.com",)
MAX_PRODUCT_URL_CHECKS_PER_RUN = 8
PRODUCT_URL_CHECK_PAUSE_SECONDS = 0.5
PRODUCT_URL_CHECK_TIMEOUT = (5, 12)
PART_RE = re.compile(r"\b\d{2}[A-Z0-9]{2,}(?:-[A-Z0-9]+){1,3}-RF\b", re.I)
PRICE_RE = re.compile(r"₹\s*([\d,]+(?:\.\d{1,2})?)")
USER_AGENT = (
    "Mozilla/5.0 (compatible; ASUSOutletTracker/0.2; "
    "+https://github.com/MagneticHydra/asus-outlet-tracker)"
)


def fetch_page(url: str) -> tuple[str, str]:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-IN,en;q=0.9",
    }
    response = requests.get(url, headers=headers, timeout=30)
    response.raise_for_status()
    return response.text, response.url


def clean_text(node) -> str:
    return " ".join(node.stripped_strings) if node else ""


def is_product_url(href: str, page_url: str) -> bool:
    absolute = urljoin(page_url, href)
    host = urlparse(absolute).netloc.lower()
    return any(host == h or host.endswith("." + h) for h in PRODUCT_LINK_HOSTS)


def is_safe_asus_product_url(value: str | None) -> bool:
    """Only check HTTPS product pages hosted on an ASUS-owned subdomain."""
    if not value:
        return False
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    return (
        parsed.scheme == "https"
        and any(host == h or host.endswith("." + h) for h in PRODUCT_LINK_HOSTS)
    )


def check_product_url(
    url: str,
    previous_check: dict | None,
    checked_at: str,
    request_get=None,
) -> dict:
    """Check an ASUS product page and extract an explicit stock CTA when present."""
    if not is_safe_asus_product_url(url):
        return {
            "status": "unknown",
            "result": "unsafe_or_non_asus_url",
            "http_status": None,
            "checked_at": checked_at,
            "hard_not_found_checks": 0,
            "availability": "unknown",
        }

    getter = request_get or requests.get
    response = None
    response_text = ""
    try:
        response = getter(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml",
                "Accept-Language": "en-IN,en;q=0.9",
                "Cache-Control": "no-cache",
            },
            timeout=PRODUCT_URL_CHECK_TIMEOUT,
            allow_redirects=True,
        )
        status_code = int(response.status_code)
        final_url = getattr(response, "url", None) or url
        body = getattr(response, "text", "")
        response_text = body if isinstance(body, str) else ""
    except requests.RequestException:
        return {
            "status": "unknown",
            "result": "network_error",
            "http_status": None,
            "checked_at": checked_at,
            "hard_not_found_checks": 0,
            "availability": "unknown",
        }
    finally:
        if response is not None:
            response.close()

    if not is_safe_asus_product_url(final_url):
        return {
            "status": "unknown",
            "result": "off_domain_redirect",
            "http_status": status_code,
            "checked_at": checked_at,
            "hard_not_found_checks": 0,
            "availability": "unknown",
        }

    previous = previous_check if isinstance(previous_check, dict) else {}
    previous_result = previous.get("result")
    previous_streak = int(previous.get("hard_not_found_checks", 0) or 0)

    if status_code in (404, 410):
        streak = previous_streak + 1 if previous_result in ("http_404", "http_410") else 1
        return {
            "status": "ghost_suspected" if streak >= 2 else "not_found_once",
            "result": f"http_{status_code}",
            "http_status": status_code,
            "checked_at": checked_at,
            "hard_not_found_checks": streak,
            "availability": "unknown",
        }

    if 200 <= status_code < 400:
        page_text = BeautifulSoup(response_text, "html.parser").get_text(" ", strip=True)
        page_availability = parse_status(page_text) if page_text else "unknown"
        return {
            "status": "reachable",
            "result": f"http_{status_code}",
            "http_status": status_code,
            "checked_at": checked_at,
            "hard_not_found_checks": 0,
            "availability": page_availability,
        }

    # 403, 429, 5xx and other inconclusive responses are not evidence of a dead page.
    return {
        "status": "unknown",
        "result": f"http_{status_code}",
        "http_status": status_code,
        "checked_at": checked_at,
        "hard_not_found_checks": 0,
        "availability": "unknown",
    }
def verify_product_urls(
    products: dict,
    previous_products: dict | None,
    checked_at: str,
    limit: int = MAX_PRODUCT_URL_CHECKS_PER_RUN,
    request_get=None,
) -> dict:
    """Rotate a small URL-check budget across available ASUS listings."""
    previous_products = previous_products if isinstance(previous_products, dict) else {}
    for key, product in products.items():
        previous = previous_products.get(key, {})
        if "url_check" not in product and isinstance(previous, dict):
            old_check = previous.get("url_check")
            if isinstance(old_check, dict):
                product["url_check"] = dict(old_check)

    candidates = [
        (key, product)
        for key, product in products.items()
        if product.get("availability") in {"available", "unknown"}
        and not product.get("missing_from_outlet")
        and is_safe_asus_product_url(product.get("url"))
    ]
    candidates.sort(key=lambda item: (
        0 if item[1].get("availability") == "unknown" else 1,
        (item[1].get("url_check") or {}).get("checked_at", ""),
        item[0],
    ))

    stats = {
        "checked": 0,
        "not_found_once": 0,
        "ghost_suspected": 0,
        "reachable": 0,
        "unknown": 0,
    }
    for key, product in candidates[:max(0, int(limit))]:
        product["url_check"] = check_product_url(
            product["url"], product.get("url_check"), checked_at, request_get=request_get
        )
        page_availability = product["url_check"].get("availability")
        if page_availability in {"available", "sold_out_or_notify"}:
            product["availability"] = page_availability
        stats["checked"] += 1
        status = product["url_check"]["status"]
        stats[status] = stats.get(status, 0) + 1
        if request_get is None:
            time.sleep(PRODUCT_URL_CHECK_PAUSE_SECONDS)
    return stats


def get_card_for_anchor(anchor):
    node = anchor
    best = anchor.parent
    for _ in range(9):
        if node is None:
            break
        text = clean_text(node)
        has_part = bool(PART_RE.search(text))
        has_price = "₹" in text
        has_stock_word = bool(re.search(r"\b(buy|notify me)\b", text, re.I))
        if has_part and has_price:
            best = node
            if has_stock_word:
                return node
        node = node.parent
    return best


def parse_status(card_text: str) -> str:
    """Prefer an unavailable CTA when both labels occur in hidden/marketing copy."""
    # Some ASUS card containers include both a hidden Buy label and the visible
    # Notify Me state, or contain the word "buy" in the product description.
    # Notify Me / Out of stock is the stronger inventory signal.
    if re.search(
        r"\b(?:notify\s*me|out\s+of\s+stock|sold\s+out|currently\s+unavailable)\b",
        card_text,
        re.I,
    ):
        return "sold_out_or_notify"
    if re.search(
        r"\b(?:buy(?:\s+now)?|add\s+to\s+cart|add\s+to\s+bag)\b",
        card_text,
        re.I,
    ):
        return "available"
    return "unknown"


def normalize_availability(value: str | None) -> str:
    """Normalize Schema.org availability URLs/text into tracker states."""
    token = str(value or "").rsplit("/", 1)[-1].strip().lower()
    if token in {"instock", "limitedavailability", "onlineonly"}:
        return "available"
    if token in {"outofstock", "soldout", "discontinued", "presale"}:
        return "sold_out_or_notify"
    return "unknown"

def classify_category(name: str) -> str:
    value = name.lower()
    if "vivobook" in value:
        return "vivobook"
    if "zenbook" in value:
        return "zenbook"
    if re.search(r"\brog\b", value):
        return "rog"
    if re.search(r"\btuf\b", value):
        return "tuf"
    if "aio" in value or "all-in-one" in value:
        return "aio"
    return "other"



# Some ASUS outlet cards expose a generic promotional badge as the anchor text.
# Recover a name only from the title immediately preceding this exact card's
# part number; never borrow a model name from a neighbouring listing.
GENERIC_CARD_NAMES = {"hot pick"}
PRODUCT_IDENTITY_OVERRIDES = {
    # Exact part/model pairing verified on the live ASUS outlet and Store pages.
    "90NB16P1-M00250-RF": {
        "name": "ASUS Vivobook S14 M3407KA-SF044WS",
        "url": "https://in.store.asus.com/amd-ai-powered-light-weight-laptop-asus-vivobook-s14-m3407ka-sf044ws-refurbished-laptop.html",
        # The scraped image was ASUS's generic ROG logo, not this laptop.
        "image_url": None,
    },
}


def recover_name_from_description(description: str, part_number: str | None) -> str | None:
    """Recover a generic card title from the text directly before its exact part number."""
    if not description or not part_number:
        return None
    part_match = re.search(re.escape(str(part_number)), description, re.I)
    if not part_match:
        return None

    heading = description[:part_match.start()]
    if "Refurbished Devices" in heading:
        heading = heading.rsplit("Refurbished Devices", 1)[-1]
    heading = heading.strip()
    heading = re.split(r"\s*[;|]\s*", heading, maxsplit=1)[0].strip()
    heading = re.sub(r"\s*\(Refurbished Laptop\)\s*$", "", heading, flags=re.I).strip()
    model = re.search(r"\b[A-Z0-9]{5,10}-[A-Z0-9]{3,15}\b", heading, re.I)
    if not model:
        return None
    candidate = heading[:model.end()].strip(" -|;")
    return candidate if candidate else None


def apply_verified_product_identity(product: dict) -> dict:
    """Apply an exact ASUS identity correction keyed by the refurbished part number."""
    part_number = str(product.get("part_number") or "").strip().upper()
    override = PRODUCT_IDENTITY_OVERRIDES.get(part_number)
    if override:
        product.update(override)
    return product


def parse_card(anchor, page_url: str) -> dict | None:
    card = get_card_for_anchor(anchor)
    card_text = clean_text(card)
    part_match = PART_RE.search(card_text)
    prices = [float(x.replace(",", "")) for x in PRICE_RE.findall(card_text)]

    name = clean_text(anchor)
    if not name or name.lower() in {"buy", "notify me"}:
        return None

    description = ""
    if card:
        paragraphs = [
            clean_text(p) for p in card.find_all(["p", "div"])
            if len(clean_text(p)) > 100
        ]
        if paragraphs:
            description = max(paragraphs, key=len)[:700]

    url = urljoin(page_url, anchor.get("href", ""))
    image_url = None
    image = card.find("img") if card else None
    if image:
        image_url = image.get("data-src") or image.get("data-original") or image.get("src")
        if image_url:
            image_url = urljoin(page_url, image_url)
    product = {
        "part_number": part_match.group(0).upper() if part_match else None,
        "name": name,
        "url": url,
        "image_url": image_url,
        "price_inr": prices[0] if prices else None,
        "original_price_inr": prices[1] if len(prices) >= 2 else None,
        "availability": parse_status(card_text),
        "description": description,
    }
    if product["name"].strip().lower() in GENERIC_CARD_NAMES:
        recovered_name = recover_name_from_description(
            description, product.get("part_number")
        )
        if recovered_name:
            product["name"] = recovered_name

    apply_verified_product_identity(product)
    product["category"] = classify_category(product["name"])
    return product


def parse_json_ld(soup: BeautifulSoup) -> list[dict]:
    found = []

    def walk(obj):
        if isinstance(obj, dict):
            typ = obj.get("@type")
            if typ == "Product" or (isinstance(typ, list) and "Product" in typ):
                offers = obj.get("offers", {})
                if isinstance(offers, list):
                    offers = offers[0] if offers else {}
                price = offers.get("price") if isinstance(offers, dict) else None
                name = obj.get("name") or ""
                found.append({
                    "part_number": obj.get("sku") or obj.get("mpn"),
                    "name": name,
                    "url": obj.get("url"),
                    "price_inr": float(price) if price not in (None, "") else None,
                    "original_price_inr": None,
                    "availability": normalize_availability(
                        offers.get("availability") if isinstance(offers, dict) else None
                    ),
                    "description": (obj.get("description") or "")[:700],
                    "category": classify_category(name),
                })
            for value in obj.values():
                walk(value)
        elif isinstance(obj, list):
            for value in obj:
                walk(value)

    for tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = tag.string or tag.get_text()
        if raw:
            try:
                walk(json.loads(raw))
            except (json.JSONDecodeError, TypeError):
                continue
    return found


def product_key(product: dict) -> str:
    return product.get("part_number") or product.get("url") or product.get("name", "")


def load_history() -> dict | None:
    if not HISTORY_FILE.exists():
        return None
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and isinstance(data.get("products"), dict) else None
    except (json.JSONDecodeError, OSError):
        return None


def validate_product_count(previous_history: dict | None, observed_count: int) -> None:
    """Fail closed if extraction suddenly loses most of the known outlet catalogue."""
    if not previous_history:
        return
    previous_products = previous_history.get("products", {})
    previous_count = len(previous_products) if isinstance(previous_products, dict) else 0
    if previous_count < 10:
        return
    minimum_expected = max(5, int(previous_count * 0.35))
    if observed_count < minimum_expected:
        raise RuntimeError(
            f"Only {observed_count} products were parsed, versus {previous_count} "
            f"in the previous baseline. Refusing to mark missing products unavailable "
            f"(minimum safe count: {minimum_expected})."
        )


def compact_product(product: dict, observed_at: str | None = None) -> dict:
    """Keep fields needed for change detection, retained cards and last-seen tracking."""
    return {
        "part_number": product.get("part_number"),
        "name": product.get("name"),
        "url": product.get("url"),
        "image_url": product.get("image_url"),
        "price_inr": product.get("price_inr"),
        "original_price_inr": product.get("original_price_inr"),
        "availability": product.get("availability", "unknown"),
        "category": product.get("category", "other"),
        "description": product.get("description"),
        "missing_from_outlet": bool(product.get("missing_from_outlet", False)),
        "missing_checks": int(product.get("missing_checks", 0) or 0),
        "missing_since": product.get("missing_since"),
        "last_seen_at": observed_at or product.get("last_seen_at"),
    }


def load_price_history() -> dict:
    """Load the long-term price archive without silently replacing corrupt data."""
    if not PRICE_HISTORY_FILE.exists():
        return {"products": {}}
    try:
        data = json.loads(PRICE_HISTORY_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise RuntimeError(f"Could not read price history safely: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("products"), dict):
        raise RuntimeError("Price history has an invalid structure; refusing to overwrite it.")
    return data


def update_price_history(history: dict, products: dict, checked_at: str) -> dict:
    """Record price changes and one daily checkpoint per product.

    This keeps a useful long-term trend without writing an identical sample
    every 15 minutes. Products missing from the outlet are not sampled.
    """
    if not isinstance(history, dict) or not isinstance(history.get("products"), dict):
        raise ValueError("history must contain a products dictionary")
    archive = history["products"]
    try:
        checked = datetime.fromisoformat(checked_at.replace("Z", "+00:00"))
        if checked.tzinfo is None:
            checked = checked.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError) as exc:
        raise ValueError("checked_at must be a valid ISO 8601 timestamp") from exc

    for key, product in products.items():
        if product.get("missing_from_outlet"):
            continue
        price = product.get("price_inr")
        if not isinstance(price, (int, float)) or price <= 0:
            continue

        record = archive.setdefault(key, {
            "part_number": product.get("part_number"),
            "name": product.get("name"),
            "observations": [],
            "lowest_price_inr": price,
            "highest_price_inr": price,
        })
        observations = record.setdefault("observations", [])
        last = observations[-1] if observations else None
        should_record = last is None
        if last:
            last_price = last.get("price_inr")
            if last_price != price:
                should_record = True
            else:
                try:
                    last_checked = datetime.fromisoformat(
                        last.get("checked_at", "").replace("Z", "+00:00")
                    )
                    if last_checked.tzinfo is None:
                        last_checked = last_checked.replace(tzinfo=timezone.utc)
                    should_record = (checked - last_checked).total_seconds() >= 86400
                except (TypeError, ValueError):
                    should_record = True

        record["part_number"] = product.get("part_number") or record.get("part_number")
        record["name"] = product.get("name") or record.get("name")
        record["lowest_price_inr"] = min(record.get("lowest_price_inr", price), price)
        record["highest_price_inr"] = max(record.get("highest_price_inr", price), price)
        if should_record:
            observations.append({"checked_at": checked_at, "price_inr": price})
            record["last_recorded_at"] = checked_at
    return history


def detect_events(previous: dict, current: dict, checked_at: str) -> list[dict]:
    events = []
    for key, now in current.items():
        before = previous.get(key)
        if before is None:
            events.append({
                "type": "new_listing",
                "product_key": key,
                "product": now,
                "checked_at": checked_at,
            })
            continue

        old_price = before.get("price_inr")
        new_price = now.get("price_inr")
        if isinstance(old_price, (int, float)) and isinstance(new_price, (int, float)):
            if new_price < old_price:
                events.append({
                    "type": "price_drop",
                    "product_key": key,
                    "product": now,
                    "old_price_inr": old_price,
                    "new_price_inr": new_price,
                    "difference_inr": round(old_price - new_price, 2),
                    "checked_at": checked_at,
                })
            elif new_price > old_price:
                events.append({
                    "type": "price_hike",
                    "product_key": key,
                    "product": now,
                    "old_price_inr": old_price,
                    "new_price_inr": new_price,
                    "difference_inr": round(new_price - old_price, 2),
                    "checked_at": checked_at,
                })

        was_missing = bool(before.get("missing_from_outlet"))
        is_missing = bool(now.get("missing_from_outlet"))
        old_missing_checks = int(before.get("missing_checks", 0) or 0)
        new_missing_checks = int(now.get("missing_checks", 0) or 0)

        # A single missed catalogue check is not enough to call a product removed.
        # The scraper only increments missing_checks after a successful full parse.
        if is_missing and was_missing and old_missing_checks < 2 <= new_missing_checks:
            events.append({
                "type": "listing_removed",
                "product_key": key,
                "product": now,
                "checked_at": checked_at,
            })

        old_status = before.get("availability", "unknown")
        new_status = now.get("availability", "unknown")
        reappeared = was_missing and not is_missing and old_missing_checks >= 2
        if old_status == "sold_out_or_notify" and new_status == "available":
            # Explicit Notify Me → Buy is a genuine stock transition, even if the
            # listing was temporarily absent from the catalogue in between.
            events.append({
                "type": "restock",
                "product_key": key,
                "product": now,
                "checked_at": checked_at,
            })
        elif reappeared:
            events.append({
                "type": "listing_reappeared",
                "product_key": key,
                "product": now,
                "checked_at": checked_at,
            })
        elif old_status in {"available", "unknown"} and new_status == "sold_out_or_notify":
            events.append({
                "type": "became_unavailable_or_notify",
                "product_key": key,
                "product": now,
                "checked_at": checked_at,
            })
    return events


def scrape(url: str, debug: bool = False) -> dict:
    html, final_url = fetch_page(url)
    soup = BeautifulSoup(html, "html.parser")
    products_by_key = {}

    for anchor in soup.find_all("a", href=True):
        if not is_product_url(anchor["href"], final_url):
            continue
        product = parse_card(anchor, final_url)
        if not product:
            continue
        if not product["part_number"] and not product["price_inr"]:
            continue
        key = product_key(product)
        if key:
            previous = products_by_key.get(key)
            score = sum(v not in (None, "", "unknown") for v in product.values())
            old_score = (
                sum(v not in (None, "", "unknown") for v in previous.values())
                if previous else -1
            )
            if score > old_score:
                products_by_key[key] = product

    products = list(products_by_key.values())
    parser_note = "HTML card extraction" if products else "No products parsed"
    if not products:
        products = parse_json_ld(soup)
        parser_note = "JSON-LD fallback" if products else (
            "No products parsed; inspect debug files and adjust selectors."
        )

    if not products:
        raise RuntimeError(
            "No ASUS products could be parsed. Existing history was left untouched "
            "to avoid false unavailable alerts."
        )

    checked_at = datetime.now(timezone.utc).isoformat()
    previous_history = load_history()
    observed_product_count = len(products)
    validate_product_count(previous_history, observed_product_count)
    current_compact = {
        product_key(p): compact_product(p, checked_at)
        for p in products if product_key(p)
    }

    # Carry forward old checks, then verify only a small rotating batch of ASUS pages.
    url_check_stats = verify_product_urls(
        current_compact,
        previous_history.get("products", {}) if previous_history else {},
        checked_at,
    )
    for product in products:
        key = product_key(product)
        if key in current_compact:
            if isinstance(current_compact[key].get("url_check"), dict):
                product["url_check"] = current_compact[key]["url_check"]
            product["availability"] = current_compact[key].get(
                "availability", product.get("availability", "unknown")
            )

    # Keep products that disappear from the outlet page in the tracked snapshot.
    # If they return later, their existing product key can be recognised as a restock.
    retained_products = []
    if previous_history is not None:
        for key, before in previous_history["products"].items():
            if key in current_compact:
                continue
            retained = dict(before)
            # Confirm removal only after two consecutive successful catalogue checks.
            retained["missing_checks"] = int(before.get("missing_checks", 0) or 0) + 1
            retained["missing_from_outlet"] = True
            retained["missing_since"] = before.get("missing_since") or checked_at
            # Absence from the catalogue is not proof of a Notify Me / sold-out state.
            # Preserve the last explicit availability and only label the listing as missing.
            current_compact[key] = retained
            retained_products.append(retained)

    all_products = products + retained_products
    result = {
        "source": final_url,
        "checked_at": checked_at,
        "product_count": observed_product_count,
        "tracked_product_count": len(all_products),
        "products": all_products,
        "parser_note": parser_note,
        "url_check_stats": url_check_stats,
    }

    OUT_DIR.mkdir(exist_ok=True)
    LATEST_FILE.write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    if previous_history is None:
        events = []
        baseline_created = True
        print("Baseline initialized; no alerts generated on the first run.")
    else:
        events = detect_events(
            previous_history["products"], current_compact, checked_at
        )
        baseline_created = False

    EVENTS_FILE.write_text(
        json.dumps({
            "checked_at": checked_at,
            "baseline_created": baseline_created,
            "event_count": len(events),
            "events": events,
        }, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    price_history = load_price_history()
    update_price_history(price_history, current_compact, checked_at)
    PRICE_HISTORY_FILE.write_text(
        json.dumps(price_history, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    HISTORY_FILE.write_text(
        json.dumps({
            "source": final_url,
            "products": current_compact,
        }, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    if debug:
        (OUT_DIR / "outlet_debug.html").write_text(html, encoding="utf-8")
        with (OUT_DIR / "links_debug.txt").open("w", encoding="utf-8") as f:
            for anchor in soup.find_all("a", href=True):
                label = clean_text(anchor)
                if label:
                    f.write(
                        f"{label[:120]} | {urljoin(final_url, anchor['href'])}\n"
                    )

    result["event_count"] = len(events)
    result["baseline_created"] = baseline_created
    return result


def main():
    parser = argparse.ArgumentParser(
        description="Scrape ASUS India's refurbished outlet and detect changes."
    )
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()

    try:
        result = scrape(args.url, args.debug)
    except (requests.RequestException, RuntimeError) as exc:
        print(f"Scrape failed safely: {exc}", file=sys.stderr)
        print(
            "Check the connection. ASUS may also block automated requests.",
            file=sys.stderr,
        )
        sys.exit(1)

    print(f"Checked: {result['checked_at']}")
    print(f"Products parsed: {result['product_count']}")
    print(f"Parser: {result['parser_note']}")
    print(f"Events detected: {result['event_count']}")
    if result["baseline_created"]:
        print("This run created the first baseline; no product alerts were generated.")
    print(f"Saved: {LATEST_FILE}, {HISTORY_FILE}, {EVENTS_FILE}, {PRICE_HISTORY_FILE}")
    for product in result["products"][:8]:
        price = product.get("price_inr")
        price_text = (
            f"₹{price:,.0f}" if isinstance(price, (int, float))
            else "price unknown"
        )
        print(
            f"- {product.get('name')} | {price_text} | "
            f"{product.get('availability')}"
        )


if __name__ == "__main__":
    main()
