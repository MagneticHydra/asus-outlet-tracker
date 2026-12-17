#!/usr/bin/env python3
"""
ASUS India Outlet Tracker — first scraper prototype.

This is a diagnostic MVP, not yet the production Discord bot.
It fetches the official ASUS India outlet page, extracts product cards
where possible, and saves a JSON snapshot for later change detection.

Run:
    py -m pip install -r requirements.txt
    py scraper.py

Optional:
    py scraper.py --url https://www.asus.com/in/deals/outlet/ --debug

The script makes one request per run and does not attempt to bypass
CAPTCHAs, login walls, bot checks, or other access controls.
"""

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
PRODUCT_LINK_HOSTS = ("asus.com",)
PART_RE = re.compile(r"\b\d{2}[A-Z0-9]{2,}(?:-[A-Z0-9]+){1,3}-RF\b", re.I)
PRICE_RE = re.compile(r"₹\s*([\d,]+(?:\.\d{1,2})?)")
USER_AGENT = (
    "Mozilla/5.0 (compatible; ASUSOutletTrackerPrototype/0.1; "
    "+https://www.asus.com/)"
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


def get_card_for_anchor(anchor):
    """Walk up the DOM and choose the smallest ancestor containing card signals."""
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
    # Prefer the explicit CTA. If both labels occur, leave status unknown.
    has_buy = bool(re.search(r"\bBuy\b", card_text, re.I))
    has_notify = bool(re.search(r"\bNotify\s*me\b", card_text, re.I))
    if has_buy and not has_notify:
        return "available"
    if has_notify and not has_buy:
        return "sold_out_or_notify"
    return "unknown"


def parse_card(anchor, page_url: str) -> dict | None:
    card = get_card_for_anchor(anchor)
    card_text = clean_text(card)
    part_match = PART_RE.search(card_text)
    prices = [float(x.replace(",", "")) for x in PRICE_RE.findall(card_text)]

    # The product title is usually the linked product name, not the CTA.
    name = clean_text(anchor)
    if not name or name.lower() in {"buy", "notify me"}:
        return None

    # The official outlet page uses two rupee values: current and original.
    current_price = prices[0] if len(prices) >= 1 else None
    original_price = prices[1] if len(prices) >= 2 else None

    # Capture a concise description without copying the whole page.
    description = ""
    if card:
        paragraphs = [
            clean_text(p) for p in card.find_all(["p", "div"])
            if len(clean_text(p)) > 100
        ]
        if paragraphs:
            description = max(paragraphs, key=len)[:700]

    url = urljoin(page_url, anchor.get("href", ""))
    part_number = part_match.group(0).upper() if part_match else None

    return {
        "part_number": part_number,
        "name": name,
        "url": url,
        "price_inr": current_price,
        "original_price_inr": original_price,
        "availability": parse_status(card_text),
        "description": description,
    }


def parse_json_ld(soup: BeautifulSoup) -> list[dict]:
    """Fallback: extract Product objects from JSON-LD if ASUS publishes them."""
    found = []

    def walk(obj):
        if isinstance(obj, dict):
            typ = obj.get("@type")
            if typ == "Product" or (isinstance(typ, list) and "Product" in typ):
                offers = obj.get("offers", {})
                if isinstance(offers, list):
                    offers = offers[0] if offers else {}
                price = offers.get("price") if isinstance(offers, dict) else None
                found.append({
                    "part_number": obj.get("sku") or obj.get("mpn"),
                    "name": obj.get("name"),
                    "url": obj.get("url"),
                    "price_inr": float(price) if price not in (None, "") else None,
                    "original_price_inr": None,
                    "availability": str(offers.get("availability", "unknown")).split("/")[-1].lower()
                    if isinstance(offers, dict) else "unknown",
                    "description": (obj.get("description") or "")[:700],
                })
            for value in obj.values():
                walk(value)
        elif isinstance(obj, list):
            for value in obj:
                walk(value)

    for tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = tag.string or tag.get_text()
        if not raw:
            continue
        try:
            walk(json.loads(raw))
        except (json.JSONDecodeError, TypeError):
            continue
    return found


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
        # Product title anchors are the best candidates; ignore CTA anchors.
        if not product["part_number"] and not product["price_inr"]:
            continue
        key = product["part_number"] or product["url"]
        if key:
            previous = products_by_key.get(key)
            # Keep the richer candidate when multiple anchors share a card.
            score = sum(v not in (None, "", "unknown") for v in product.values())
            old_score = sum(v not in (None, "", "unknown") for v in previous.values()) if previous else -1
            if score > old_score:
                products_by_key[key] = product

    products = list(products_by_key.values())
    if not products:
        products = parse_json_ld(soup)

    result = {
        "source": final_url,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "product_count": len(products),
        "products": products,
        "parser_note": (
            "HTML card extraction" if products and products_by_key
            else "JSON-LD fallback" if products
            else "No products parsed; inspect debug files and adjust selectors."
        ),
    }

    OUT_DIR.mkdir(exist_ok=True)
    (OUT_DIR / "latest.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    if debug:
        (OUT_DIR / "outlet_debug.html").write_text(html, encoding="utf-8")
        with (OUT_DIR / "links_debug.txt").open("w", encoding="utf-8") as f:
            for a in soup.find_all("a", href=True):
                label = clean_text(a)
                if label:
                    f.write(f"{label[:120]} | {urljoin(final_url, a['href'])}\n")

    return result


def main():
    parser = argparse.ArgumentParser(description="Scrape ASUS India's refurbished outlet.")
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--debug", action="store_true", help="Save HTML and link diagnostics.")
    args = parser.parse_args()

    try:
        result = scrape(args.url, args.debug)
    except requests.RequestException as exc:
        print(f"Request failed: {exc}", file=sys.stderr)
        print("Check your connection. The site may also block automated requests.", file=sys.stderr)
        sys.exit(1)

    print(f"Checked: {result['checked_at']}")
    print(f"Products parsed: {result['product_count']}")
    print(f"Parser: {result['parser_note']}")
    print(f"Saved: {OUT_DIR / 'latest.json'}")
    for product in result["products"][:8]:
        price = product.get("price_inr")
        price_text = f"₹{price:,.0f}" if isinstance(price, (int, float)) else "price unknown"
        print(f"- {product.get('name')} | {price_text} | {product.get('availability')}")
    if result["product_count"] == 0:
        print("Run again with --debug and share data/outlet_debug.html or links_debug.txt.")


if __name__ == "__main__":
    main()
