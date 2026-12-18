#!/usr/bin/env python3
"""Enrich ASUS outlet snapshots from official product pages, with a local cache."""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

LATEST_FILE = Path("data/latest.json")
CACHE_FILE = Path("data/product_details.json")
USER_AGENT = (
    "Mozilla/5.0 (compatible; ASUSOutletTracker/0.3; "
    "+https://github.com/MagneticHydra/asus-outlet-tracker)"
)
CACHE_DAYS = 90
PAUSE_SECONDS = 0.35

FIELD_ALIASES = {
    "cpu": ("processor", "cpu"),
    "gpu": ("graphics card", "graphics", "gpu"),
    "ram": ("memory", "ram"),
    "storage": ("storage", "ssd"),
    "display": ("display", "panel"),
    "os": ("operating system", "os"),
    "wifi": ("wi-fi", "wifi", "wireless"),
    "weight": ("weight",),
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return utc_now().isoformat()


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def clean_text(node) -> str:
    return " ".join(node.stripped_strings) if node else ""


def product_key(product: dict) -> str:
    return str(product.get("part_number") or product.get("url") or product.get("name") or "")


def safe_asus_url(value: str | None, base_url: str) -> str | None:
    if not value:
        return None
    absolute = urljoin(base_url, value.strip())
    parsed = urlparse(absolute)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not (host == "asus.com" or host.endswith(".asus.com")):
        return None
    return absolute


def pairs_from_page(soup: BeautifulSoup) -> dict[str, str]:
    pairs: dict[str, str] = {}

    def add(label: str, value: str) -> None:
        key = re.sub(r"\s+", " ", label).strip().lower().rstrip(":")
        val = re.sub(r"\s+", " ", value).strip()
        if key and val and len(val) <= 600:
            pairs[key] = val

    for row in soup.find_all("tr"):
        cells = [clean_text(cell) for cell in row.find_all(["th", "td"], recursive=False)]
        if len(cells) >= 2:
            add(cells[0], " ".join(cells[1:]))

    for dt in soup.find_all("dt"):
        dd = dt.find_next_sibling("dd")
        if dd:
            add(clean_text(dt), clean_text(dd))

    # ASUS product templates can expose the same key/value data in div-based rows.
    for item in soup.select(".product.attribute, .additional-attributes-wrapper .item"):
        label = item.select_one(".type, .label, .attribute-label")
        value = item.select_one(".value, .attribute-value")
        if label and value:
            add(clean_text(label), clean_text(value))

    # Some page templates render the tech-spec labels and values as adjacent text.
    for node in soup.find_all(string=re.compile(
        r"^(Processor|Graphics Card|Memory|Storage|Display|Operating System|Wi-?Fi|Weight)\s*[:：]?$",
        re.I,
    )):
        label = str(node).strip().rstrip(":：")
        parent = node.parent
        value_node = parent.find_next_sibling()
        if value_node:
            add(label, clean_text(value_node))
    return pairs


def map_specs(pairs: dict[str, str]) -> dict[str, str]:
    specs: dict[str, str] = {}
    for output_key, aliases in FIELD_ALIASES.items():
        for label, value in pairs.items():
            if any(alias == label or alias in label for alias in aliases):
                specs[output_key] = value[:300]
                break
    return specs


def extract_image(soup: BeautifulSoup, page_url: str) -> str | None:
    meta = soup.find("meta", attrs={"property": "og:image"})
    if not meta:
        meta = soup.find("meta", attrs={"name": "twitter:image"})
    if meta and meta.get("content"):
        image_url = safe_asus_url(meta["content"], page_url)
        if image_url:
            return image_url

    candidates = soup.select(
        "img.product-image-photo, img.fotorama__img, img[data-src], img[src]"
    )
    for image in candidates:
        raw = image.get("data-src") or image.get("data-original") or image.get("src")
        image_url = safe_asus_url(raw, page_url)
        if image_url and not any(word in image_url.lower() for word in ("logo", "icon", "placeholder")):
            return image_url
    return None


def fetch_details(url: str) -> dict:
    response = requests.get(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-IN,en;q=0.9",
        },
        timeout=18,
    )
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    pairs = pairs_from_page(soup)
    specs = map_specs(pairs)

    description = ""
    for heading in soup.find_all(["h2", "h3", "strong"]):
        if "product description" in clean_text(heading).lower():
            container = heading.parent
            description = clean_text(container)[:700]
            if description:
                break

    image_url = extract_image(soup, response.url)
    return {
        "specs": specs,
        "image_url": image_url,
        "detail_description": description or None,
        "condition": "ASUS refurbished",
        "details_checked_at": iso_now(),
    }


def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def main() -> None:
    snapshot = load_json(LATEST_FILE, None)
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("products"), list):
        raise SystemExit("data/latest.json is missing or invalid.")

    cache = load_json(CACHE_FILE, {})
    if not isinstance(cache, dict):
        cache = {}

    now = utc_now()
    updated = 0
    fetched = 0
    failed = 0

    for product in snapshot["products"]:
        key = product_key(product)
        if not key:
            continue

        cached = cache.get(key, {})
        checked = parse_time(cached.get("details_checked_at"))
        age_seconds = (now - checked).total_seconds() if checked else None
        cache_is_fresh = (
            age_seconds is not None
            and (
                (cached.get("status") == "ok" and age_seconds < CACHE_DAYS * 86400)
                or (cached.get("status") == "partial" and age_seconds < 24 * 60 * 60)
                or (cached.get("status") == "error" and age_seconds < 6 * 60 * 60)
            )
        )

        if not cache_is_fresh and product.get("url"):
            try:
                details = fetch_details(product["url"])
                cache_status = "ok" if details.get("specs") else "partial"
                cache[key] = {"status": cache_status, **details}
                fetched += 1
                time.sleep(PAUSE_SECONDS)
            except (requests.RequestException, ValueError) as exc:
                cache[key] = {
                    "status": "error",
                    "details_checked_at": iso_now(),
                    "error": str(exc)[:180],
                }
                failed += 1
                print(f"Details unavailable for {key}: {exc}")

        cached = cache.get(key, {})
        if cached.get("status") in {"ok", "partial"}:
            for field in ("specs", "image_url", "detail_description", "condition", "details_checked_at"):
                value = cached.get(field)
                if value not in (None, "", {}):
                    product[field] = value
                    updated += 1

        # The listing page description is retained as a fallback.
        if not product.get("detail_description") and product.get("description"):
            product["detail_description"] = product["description"]

    LATEST_FILE.write_text(
        json.dumps(snapshot, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    CACHE_FILE.parent.mkdir(exist_ok=True)
    CACHE_FILE.write_text(
        json.dumps(cache, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print(f"Product details cached: {len(cache)}")
    print(f"Product pages fetched this run: {fetched}")
    print(f"Product detail fetch failures: {failed}")
    print(f"Snapshot fields enriched: {updated}")


if __name__ == "__main__":
    main()
