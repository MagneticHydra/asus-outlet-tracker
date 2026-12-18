#!/usr/bin/env python3
"""Extract only specifications explicitly stated on the official ASUS outlet cards.

Individual product detail pages are not fetched. This keeps the scheduled checker
within the public outlet listing and avoids treating blocked pages as missing specs.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

LATEST_FILE = Path("data/latest.json")
CACHE_FILE = Path("data/product_details.json")


CPU_PATTERNS = (
    re.compile(
        r"Snapdragon®?\s+X(?:\s+(?:Plus|Elite))?(?:\s+Series)?(?:\s+(?:CPU|processor))?",
        re.I,
    ),
    re.compile(
        r"Intel®?\s+Core™?\s+(?:Ultra(?:\s+[3579])?(?:\s*\(Series\s+\d+\))?(?:\s+Processor)?(?:\s+\d+[A-Z0-9]+)?|[3579]\s+\d+[A-Z0-9]+)(?:\s+Processor)?",
        re.I,
    ),
    re.compile(
        r"AMD\s+Ryzen™?\s+(?:AI\s+)?[3579](?:\s+\d+[A-Z0-9]+)?(?:\s+Processor)?",
        re.I,
    ),
    re.compile(r"AMD\s+Ryzen™?\s+processors", re.I),
)

GPU_PATTERNS = (
    re.compile(
        r"NVIDIA®?\s+(?:GeForce\s+)?RTX™?\s+\d{3,4}(?:\s+Laptop)?(?:\s+GPU)?(?:\s*\([^)]{1,30}\))?",
        re.I,
    ),
    re.compile(r"Intel\s+Arc™?\s+graphics", re.I),
    re.compile(r"AMD\s+Radeon™?\s+graphics", re.I),
    re.compile(r"Qualcomm\s+Adreno(?:\s+graphics)?", re.I),
)

RAM_PATTERNS = (
    re.compile(
        r"\b\d{1,3}\s?GB\s+(?:LPDDR\dX?|DDR\d(?:-\d+)?)(?:\s+(?:RAM|memory))?",
        re.I,
    ),
    re.compile(r"\b\d{1,3}\s?GB\s+RAM\b", re.I),
    re.compile(r"\b\d{1,3}\s?GB\s+memory\b", re.I),
)

STORAGE_PATTERNS = (
    re.compile(
        r"\b\d+(?:\.\d+)?\s?(?:TB|GB)\s+(?:(?:M\.2|PCIe(?:\s+Gen\d)?)\s+)*(?:NVMe\s+)?SSD\b",
        re.I,
    ),
)

DISPLAY_PATTERNS = (
    re.compile(
        r"\b\d{2,3}(?:\.\d+)?\s?cms?\s*\(\d{1,2}(?:\.\d+)?\)\s*(?:FHD\+?|WUXGA|WQXGA|2\.5K|3K|4K)[^.!?]{0,50}?(?:display|OLED|IPS|NanoEdge|touchscreen)",
        re.I,
    ),
    re.compile(
        r"\b\d{1,2}(?:\.\d)?\s*(?:-|\s)?inch(?:es)?\b[^.!?]{0,70}?(?:display|OLED|IPS|NanoEdge|touchscreen)",
        re.I,
    ),
    re.compile(
        r"\b\d{1,2}:\d{1,2}\s+(?:FHD\+?|WUXGA|WQXGA|2\.5K|3K|4K)[^.!?]{0,55}?(?:display|OLED|IPS|NanoEdge|touchscreen)",
        re.I,
    ),
    re.compile(
        r"\b(?:FHD\+?|WUXGA|WQXGA|2\.5K|3K|4K)\s+\d{2,3}\s?Hz\s+(?:OLED|IPS)?[^.!?]{0,40}?(?:display|touchscreen)",
        re.I,
    ),
    re.compile(
        r"\b(?:3K|2\.5K|4K)\s+\d{2,3}\s?Hz\s+OLED\s+touchscreen\b",
        re.I,
    ),
)


def first_match(text: str, patterns: tuple[re.Pattern, ...]) -> str | None:
    for pattern in patterns:
        match = pattern.search(text)
        if match:
            return " ".join(match.group(0).split()).strip(" ,;")
    return None


def extract_specs_from_text(description: str, name: str = "") -> dict[str, str]:
    """Return only components with explicit text evidence; never infer a spec."""
    text = " ".join(f"{name} {description}".split())
    patterns = {
        "cpu": CPU_PATTERNS,
        "gpu": GPU_PATTERNS,
        "ram": RAM_PATTERNS,
        "storage": STORAGE_PATTERNS,
        "display": DISPLAY_PATTERNS,
    }
    specs = {}
    for key, regexes in patterns.items():
        value = first_match(text, regexes)
        if value:
            specs[key] = value[:300]

    if re.search(r"\bWi-?Fi\s*7\b", text, re.I):
        specs["wifi"] = "Wi-Fi 7"
    elif re.search(r"\bWi-?Fi\s*6E\b", text, re.I):
        specs["wifi"] = "Wi-Fi 6E"
    elif re.search(r"\bWi-?Fi\s*6\b", text, re.I):
        specs["wifi"] = "Wi-Fi 6"

    weight = re.search(r"\b(?:at\s+)?(?:just\s+)?(?:under\s+)?\d+(?:\.\d+)?\s?kg\b", text, re.I)
    if weight:
        specs["weight"] = weight.group(0).strip()
    return specs


def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def product_key(product: dict) -> str:
    return str(product.get("part_number") or product.get("url") or product.get("name") or "")


def main() -> None:
    snapshot = load_json(LATEST_FILE, None)
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("products"), list):
        raise SystemExit("data/latest.json is missing or invalid.")

    old_cache = load_json(CACHE_FILE, {})
    if not isinstance(old_cache, dict):
        old_cache = {}
    cache = {}
    enriched = 0
    partial = 0

    for product in snapshot["products"]:
        key = product_key(product)
        if not key:
            continue

        description = str(product.get("description") or product.get("detail_description") or "")
        specs = extract_specs_from_text(description, str(product.get("name") or ""))
        product["specs"] = specs
        product["condition"] = "ASUS refurbished"
        if description:
            product["detail_description"] = description[:700]

        # Cache the derived data for auditability, but re-evaluate when ASUS changes its copy.
        cache[key] = {
            "status": "ok" if specs else "partial",
            "specs": specs,
            "description": description[:700] or None,
            "image_url": product.get("image_url"),
            "condition": product["condition"],
        }
        if specs:
            enriched += 1
        else:
            partial += 1

    CACHE_FILE.parent.mkdir(exist_ok=True)
    CACHE_FILE.write_text(
        json.dumps(cache, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    LATEST_FILE.write_text(
        json.dumps(snapshot, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print(f"Products with at least one explicit spec: {enriched}")
    print(f"Products with no extractable specs in listing copy: {partial}")
    print("No individual product pages were requested.")
    print(f"Previous cached records replaced: {len(old_cache)}")


if __name__ == "__main__":
    main()
