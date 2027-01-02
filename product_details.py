#!/usr/bin/env python3
"""Enrich ASUS refurbished listings from their exact official product pages.

The outlet description is the first source. Missing specs may be filled only from
the linked ASUS India product page after the page's refurbished part number and
model number are verified. Unverified pages never contribute specifications.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

LATEST_FILE = Path("data/latest.json")
CACHE_FILE = Path("data/product_details.json")
USER_AGENT = (
    "Mozilla/5.0 (compatible; ASUSOutletTracker/0.4; "
    "+https://github.com/MagneticHydra/asus-outlet-tracker)"
)
ALLOWED_PRODUCT_HOSTS = {"in.store.asus.com"}
ALLOWED_PUBLIC_HOSTS = {"www.asus.com", "rog.asus.com"}

ASUS_PUBLIC_SPEC_PAGES = {
    "X1607QA": "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-16-x1607q/techspec/",
    "X1407QA": "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-14-x1407q/techspec/",
    "X1407CA": "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-14-x1407/techspec/",
    "UX3407QA": "https://www.asus.com/in/laptops/for-home/zenbook/asus-zenbook-a14-ux3407/techspec/",
    "UX3407RA": "https://www.asus.com/in/laptops/for-home/zenbook/asus-zenbook-a14-ux3407/techspec/",
    "UX5406AA": "https://www.asus.com/in/laptops/for-home/zenbook/asus-zenbook-s-14-ux5406/techspec/",
    "UX3405CA": "https://www.asus.com/in/laptops/for-home/zenbook/asus-zenbook-14-oled-ux3405/techspec/",
    "UM3406GA": "https://www.asus.com/in/laptops/for-home/zenbook/asus-zenbook-14-oled-um3406/techspec/",
    "E1504FA": "https://www.asus.com/in/laptops/for-home/vivobook/vivobook-go-15-oled-e1504f/techspec/",
    "M3607KA": "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-s16-m3607/techspec/",
    "TP3402VAO": "https://www.asus.com/in/laptops/for-home/vivobook/vivobook-s-14-flip-tp3402/techspec/",
    "M1407KA": "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-14-m1407/techspec/",
    "S3407CA": "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-s14-s3407/techspec/",
    "S3407VA": "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-s14-s3407/techspec/",
    "TP3407SA": "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-14-flip-tp3407/techspec/",
    "FX607VJB": "https://www.asus.com/in/laptops/for-gaming/tuf-gaming/asus-tuf-gaming-f16-2024/techspec/",
    "UX8407AA": "https://www.asus.com/in/laptops/for-home/zenbook/asus-zenbook-duo-ux8407/techspec/",
    "X1504VAP": "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-15-x1504/techspec/",
    "X1504VA": "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-15-x1504/techspec/",
    "X1504MA": "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-15-x1504/techspec/",
    "X1404VAP": "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-14-x1404/techspec/",
    "X1404VA": "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-14-x1404/techspec/",
    "M1502NAQ": "https://www.asus.com/in/laptops/for-home/vivobook/vivobook-15-m1502/techspec/",
    "M1605NAQ": "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-16-m1605/techspec/",
    "M3407KA": "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-s14-m3407/techspec/",
    "M3407HA": "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-s14-m3407/techspec/",
    "S3407QA": "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-s14-s3407q/techspec/",
    "UX5406SA": "https://www.asus.com/in/laptops/for-home/zenbook/asus-zenbook-s-14-ux5406/techspec/",
    "UM5606GA": "https://www.asus.com/in/laptops/for-home/zenbook/asus-zenbook-s-16-um5606/techspec/",
    "FA608PP": "https://www.asus.com/in/laptops/for-gaming/tuf-gaming/asus-tuf-gaming-a16-2025/techspec/",
    "V440VA": "https://www.asus.com/in/displays-desktops/all-in-one-pcs/asus-aio/asus-v400-aio-v440va/techspec/",
    "V470VA": "https://www.asus.com/in/displays-desktops/all-in-one-pcs/asus-aio/asus-v400-aio-v470va/techspec/",
    "VM670KA": "https://www.asus.com/in/displays-desktops/all-in-one-pcs/asus-aio/asus-v600-aio-vm670/techspec/",
    "FX608JHR": "https://www.asus.com/in/laptops/for-gaming/tuf-gaming/asus-tuf-gaming-f16-2025/techspec/",
}

ASUS_PUBLIC_WHERE_TO_BUY_PAGES = {
    "X1504VAP": "https://www.asus.com/in/laptops/for-home/vivobook/asus-vivobook-15-x1504/where-to-buy/",
}

ASUS_PUBLIC_ROG_PAGES = {
    "G614PH": "https://rog.asus.com/in/laptops/rog-strix/rog-strix-g16-2025-g614/spec/",
    "GA403WR": "https://rog.asus.com/laptops/rog-zephyrus/rog-zephyrus-g14-2025/spec/",
    "G635LX": "https://rog.asus.com/laptops/rog-strix/rog-strix-scar-16-2025/spec/",
}
REFRESH_DAYS = 30
FAILED_RETRY_HOURS = 6
OFFICIAL_PARSER_VERSION = 3
PUBLIC_PARSER_VERSION = 4
CORE_SPEC_KEYS = ("cpu", "gpu", "ram", "storage", "display")
REQUEST_PAUSE_SECONDS = 0.25

CPU_PATTERNS = (
    re.compile(r"Intel®?\s+Core™?\s+[3579]\s+Processor\s+\d+[A-Z0-9]+", re.I),
    re.compile(
        r"Snapdragon®?\s+X(?:\s+(?:Plus|Elite))?(?:\s+Series)?(?:\s+(?:CPU|processor))?",
        re.I,
    ),
    re.compile(
        r"Intel®?\s+Core™?\s+(?:Ultra(?:\s+[3579])?(?:\s*\(Series\s+\d+\))?(?:\s+Processor)?(?:\s+\d+[A-Z0-9]+)?|[3579]\s+\d+[A-Z0-9]+)(?:\s+Processor)?",
        re.I,
    ),
    re.compile(
        r"AMD\s+Ryzen™?\s+(?:AI\s+)?[3579](?:\s+(?:HX|HS|U|C|Z)?\s*\d+[A-Z0-9]+)?(?:\s+Processor)?",
        re.I,
    ),
    re.compile(r"AMD\s+Ryzen™?\s+processors", re.I),
)

GPU_PATTERNS = (
    re.compile(
        r"NVIDIA\s*®?\s+(?:GeForce\s*®?\s+)?RTX\s*™?\s+\d{3,4}(?:\s+Laptop)?(?:\s+GPU)?(?:\s*\([^)]{1,30}\))?",
        re.I,
    ),
    re.compile(r"Intel\s+Arc™?(?:\s+[A-Z]?\d{3,4}[A-Z]?)?(?:\s+graphics)?", re.I),
    re.compile(r"Intel®?\s+Graphics", re.I),
    re.compile(r"AMD\s+Radeon™?(?:\s+[A-Z]?\d{3,4}[A-Z]?)?(?:\s+graphics)?", re.I),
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
        r"\b\d+(?:\.\d+)?\s?(?:TB|GB)\s+(?:(?:M\.2|PCIe(?:\s+(?:Gen)?\d+(?:\.\d+)?)?|NVMe™?)\s+)*SSD\b",
        re.I,
    ),
)

DISPLAY_PATTERNS = (
    re.compile(
        r"\b\d{2,3}(?:\.\d+)?\s?cms?\s*\(\d{1,2}(?:\.\d+)?\)\s*(?:FHD\+?|WUXGA|WQXGA|2\.5K|3K|4K)[^.!?]{0,90}",
        re.I,
    ),
    re.compile(
        r"\b\d{1,2}(?:\.\d)?\s*(?:- |-)??inch(?:es)?\b[^!?]{0,85}?(?:display|screen)",
        re.I,
    ),
    re.compile(
        r"\b\d{1,2}:\d{1,2}\s+(?:FHD\+?|WUXGA|WQXGA|2\.5K|3K|4K)[^.!?]{0,70}",
        re.I,
    ),
)

LABEL_ALIASES = {
    "processor": "cpu",
    "cpu": "cpu",
    "graphics card": "gpu",
    "graphics": "gpu",
    "integrated gpu": "gpu_integrated",
    "display": "display",
    "memory": "ram",
    "ram": "ram",
    "storage": "storage",
    "wifi": "wifi",
    "wi-fi": "wifi",
    "weight (kg)": "weight",
    "weight": "weight",
    "operating system": "os",
    "neural processor": "npu",
    "graphics card": "gpu",
    "expansion slots (includes used)": "expansion_slots",
    "i/o ports": "ports",
    "keyboard & touchpad": "keyboard",
    "keyboard and touchpad": "keyboard",
    "camera": "camera",
    "audio": "audio",
    "network and communication": "network",
    "battery": "battery",
    "power supply": "power",
    "dimensions (w x d x h)": "dimensions",
    "built-in apps": "built_in_apps",
    "myasus features": "myasus_features",
    "exclusive subscription offers": "subscription_offers",
    "microsoft office": "office",
    "security": "security",
    "military grade": "military_grade",
    "ecolabels & compliances": "compliance",
    "additional features": "additional_features",
    "top case-material": "chassis_material",
    "color": "color",
    "color gamut": "color_gamut",
    "refresh rate": "refresh_rate",
    "bluetooth": "bluetooth",
}


def display_attributes_from_text(display_text: str | None) -> dict[str, str]:
    """Extract only display details explicitly present in an ASUS display string.

    The original display value is never rewritten. Derived fields are added only
    when the source string contains the corresponding label and numeric value.
    """
    text = str(display_text or "")
    attributes: dict[str, str] = {}
    gamut_patterns = (
        ("sRGB", r"\bsRGB\s*[:=]\s*(\d+(?:\.\d+)?)\s*(%)?"),
        ("DCI-P3", r"\bDCI[- ]?P3\s*[:=]\s*(\d+(?:\.\d+)?)\s*(%)?"),
        ("NTSC", r"\bNTSC\s*[:=]\s*(\d+(?:\.\d+)?)\s*(%)?"),
        ("Adobe RGB", r"\bAdobe(?:\s*RGB)?\s*[:=]\s*(\d+(?:\.\d+)?)\s*(%)?"),
    )
    gamut_values = []
    for label, pattern in gamut_patterns:
        match = re.search(pattern, text, re.I)
        if match:
            suffix = "%" if match.group(2) else ""
            gamut_values.append(f"{label}: {match.group(1)}{suffix}")
    if gamut_values:
        attributes["color_gamut"] = "; ".join(gamut_values)

    refresh = re.search(
        r"(?:refresh\s*rate\s*[:=]?\s*)?(\d{2,3}(?:\.\d+)?)\s*Hz\b",
        text,
        re.I,
    )
    if refresh:
        attributes["refresh_rate"] = f"{refresh.group(1)} Hz"
    return attributes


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


def extract_model_number(
    name: str,
    product_url: str | None = None,
    description: str | None = None,
) -> str | None:
    """Find the hardware model code in the title, URL, or exact ASUS listing copy."""
    source = " ".join((str(name or ""), str(product_url or ""), str(description or "")))
    matches = re.findall(r"\b[A-Z0-9]{5,10}-[A-Z0-9]{3,15}\b", source, re.I)
    for match in matches:
        candidate = match.upper()
        prefix, suffix = candidate.split("-", 1)
        # Refurbishment SKUs and generic URL fragments are not hardware model codes.
        if prefix.startswith(("90NB", "90NR", "90PT")):
            continue
        if not re.search(r"\d", prefix) or not re.search(r"\d", suffix):
            continue
        return candidate
    return None


def normalize_label(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().lower())


def parse_labeled_specs(page_text: str) -> dict[str, str]:
    """Read labelled values from ASUS's Tech Specs table and description bullets."""
    lines = [" ".join(line.split()).strip() for line in page_text.splitlines()]
    fields: dict[str, str] = {}

    for index, line in enumerate(lines):
        if not line:
            continue

        label = ""
        value = ""
        match = re.match(r"^([^|:：]{2,40}?)\s*(?:\||:|：)\s*(.*)$", line)
        if match:
            label = normalize_label(match.group(1))
            value = match.group(2).strip()
        else:
            possible_label = normalize_label(line).rstrip(":：")
            if possible_label in LABEL_ALIASES and index + 1 < len(lines):
                label = possible_label
                value = lines[index + 1].strip()

        if label in LABEL_ALIASES and value:
            fields[LABEL_ALIASES[label]] = value[:300]

    specs: dict[str, str] = {}
    for key in dict.fromkeys(LABEL_ALIASES.values()):
        value = fields.get(key)
        if value:
            specs[key] = value

    if not specs.get("gpu") and fields.get("gpu_integrated"):
        specs["gpu"] = fields["gpu_integrated"]

    if fields.get("weight"):
        weight = fields["weight"]
        specs["weight"] = weight if re.search(r"\bkg\\b", weight, re.I) else f"{weight} kg"

    return specs


def extract_included_benefit(page_text: str) -> str | None:
    """Capture a product-specific included code only when the page explicitly shows it."""
    lines = [" ".join(line.split()).strip() for line in page_text.splitlines()]

    # Typical format:
    # Includes
    # PROMOCODE (-₹12,345)
    for index, line in enumerate(lines):
        if normalize_label(line).rstrip(":：") not in {"include", "includes"}:
            continue
        for candidate in lines[index + 1:index + 4]:
            match = re.match(
                r"^([A-Z][A-Z0-9_-]{5,24})\s*\(([^)]{1,70}(?:₹|rs\.?)[^)]{0,70})\)$",
                candidate,
                re.I,
            )
            if match:
                return f"{match.group(1)} ({match.group(2)})"

    explicit = re.search(
        r"\b(?:coupon|promo)\s+code\s*[:：-]\s*([A-Z0-9_-]{5,24})\b",
        page_text,
        re.I,
    )
    if explicit:
        return explicit.group(1).upper()
    return None


def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def product_key(product: dict) -> str:
    return str(product.get("part_number") or product.get("url") or product.get("name") or "")


def trusted_product_url(value: str | None) -> bool:
    if not value:
        return False
    parsed = urlparse(value)
    return parsed.scheme == "https" and parsed.hostname in ALLOWED_PRODUCT_HOSTS


def normalize_part_number(value: str | None) -> str:
    """Normalize ASUS refurbished SKUs to their underlying retail part number."""
    return re.sub(r"-RF$", "", str(value or "").strip().upper())


ASUS_EXACT_STORE_SPEC_URLS = {
    # Catalog-indexed ASUS Store pages; each page is checked against the
    # exact base part number and full model before any specs are accepted.
    "90NB0VR1-M00170-RF": "https://in.store.asus.com/rog/catalog/product/view/id/11488",
    "90NB0ZR1-M04J40-RF": "https://in.store.asus.com/rog/catalog/product/view/id/12223",
    "90NB0ZR2-M04J50-RF": "https://in.store.asus.com/rog/catalog/product/view/id/12232",
    "90NB1681-M00650-RF": "https://in.store.asus.com/rog/catalog/product/view/id/11431",
    "90PT03W1-M00FP0-RF": "https://in.store.asus.com/rog/catalog/product/view/id/10822",
    "90NB16E2-M009P0-RF": "https://in.store.asus.com/rog/catalog/product/view/id/12450",
    "90PT0455-M00CW0-RF": "https://in.store.asus.com/rog/catalog/product/view/id/11953",
    "90NB14W3-M02E60-RF": "https://in.store.asus.com/rog/catalog/product/view/id/12865",
}

# Exact SKU specifications taken from the matching ASUS product pages. These
# are used only when both the full model number and refurbished part number
# match. They make the fallback deterministic when ASUS blocks page requests.
ASUS_VERIFIED_SKU_SPECS = {
    "90NB0VR1-M00170-RF": {
        "model_number": "UX582ZM-H901WS",
        "source_url": "https://in.store.asus.com/rog/catalog/product/view/id/11488",
        "specs": {
            "cpu": "Intel Core i9-12900H",
            "gpu": "NVIDIA GeForce RTX 3060 Laptop GPU 6GB",
            "ram": "32GB LPDDR5 onboard",
            "storage": "1TB M.2 NVMe PCIe 4.0 SSD",
            "display": "15.6-inch 4K OLED touchscreen, up to 550 nits",
        },
    },
    "90NB0ZR1-M07NA0-RF": {
        "model_number": "E1504FA-BQ5489WS",
        "source_url": "https://in.store.asus.com/rog/asus-vivobook-go-15-e1504fa-bq5489ws-amd-ryzen-student-laptop.html",
        "specs": {
            "cpu": "AMD Ryzen 3 30 Processor",
            "gpu": "AMD Radeon Graphics",
            "ram": "8GB LPDDR5 onboard",
            "storage": "256GB M.2 NVMe PCIe SSD",
            "display": "15.6-inch FHD (1920 x 1080), 60Hz, 250 nits",
        },
    },
    "90NB0ZR3-M05810-RF": {
        "model_number": "E1504FA-BQ2117WS",
        "source_url": "https://in.store.asus.com/asus-vivobook-go-15-e1504fa-bq2117ws-amd-ryzen-student-laptop.html",
        "specs": {
            "cpu": "AMD Ryzen 3 30 Processor",
            "gpu": "AMD Radeon Graphics",
            "ram": "8GB LPDDR5 onboard",
            "storage": "512GB M.2 NVMe PCIe 3.0 SSD",
            "display": "15.6-inch FHD (1920 x 1080), 60Hz, 250 nits",
        },
    },
    "90NB13Y1-M01R00-RF": {
        "model_number": "X1504VAP-BQ1322WS",
        "source_url": "https://in.store.asus.com/asus-vivobook-15-x1504vap-bq1322ws-intel-core-student-laptop.html",
        "specs": {
            "cpu": "Intel Core 3 Processor 100U",
            "gpu": "Intel Graphics",
            "ram": "8GB DDR5 onboard, upgradeable to 24GB",
            "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
            "display": "15.6-inch FHD (1920 x 1080), 60Hz, 250 nits",
        },
    },
    "90NB17T1-M00080-RF": {
        "model_number": "X1504VAP-IN006WS",
        "source_url": "https://in.store.asus.com/asus-vivobook-15-x1504vap-in006ws-intel-core-student-laptop.html",
        "specs": {
            "cpu": "Intel Core 3 Processor 100U",
            "gpu": "Intel UHD Graphics",
            "ram": "8GB DDR5 onboard, upgradeable to 24GB",
            "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
            "display": "15.6-inch FHD (1920 x 1080), 60Hz, 250 nits",
        },
    },
    "90NB17I3-M00RU0-RF": {
        "model_number": "X1504MA-BQ424WS",
        "source_url": "https://in.store.asus.com/rog/asus-vivobook-15-x1504ma-bq424ws-intel-core-student-laptop.html",
        "specs": {
            "cpu": "Intel Core 3 Processor 304",
            "gpu": "Intel Graphics",
            "ram": "8GB DDR5 SO-DIMM",
            "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
            "display": "15.6-inch FHD (1920 x 1080), 60Hz, 250 nits",
        },
    },
    "90NB17T2-M000D0-RF": {
        "model_number": "X1504VAP-IN011WS",
        "source_url": "https://in.store.asus.com/asus-vivobook-15-x1504vap-in011ws-intel-core-student-laptop.html",
        "specs": {
            "cpu": "Intel Core 5 Processor 120U",
            "gpu": "Intel Graphics",
            "ram": "8GB DDR5 onboard, upgradeable to 24GB",
            "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
            "display": "15.6-inch FHD (1920 x 1080), 60Hz, 250 nits",
        },
    },
    "90NB17T1-M000E0-RF": {
        "model_number": "X1504VAP-IN012WS",
        "source_url": "https://in.store.asus.com/asus-vivobook-15-x1504vap-in012ws-intel-core-student-laptop.html",
        "specs": {
            "cpu": "Intel Core 5 Processor 120U",
            "gpu": "Intel Graphics",
            "ram": "8GB DDR5 onboard, upgradeable to 24GB",
            "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
            "display": "15.6-inch FHD (1920 x 1080), 60Hz, 250 nits",
        },
    },
    "90NB0ZR1-M04J40-RF": {
        "model_number": "E1504FA-BQ2113WS",
        "source_url": "https://in.store.asus.com/rog/catalog/product/view/id/12223",
        "specs": {
            "cpu": "AMD Ryzen 5 40 Processor",
            "gpu": "AMD Radeon Graphics",
            "ram": "16GB LPDDR5 onboard",
            "storage": "512GB M.2 NVMe PCIe 3.0 SSD",
            "display": "15.6-inch FHD (1920 x 1080), 60Hz, 250 nits",
        },
    },
    "90NB0ZR2-M04J50-RF": {
        "model_number": "E1504FA-BQ2116WS",
        "source_url": "https://in.store.asus.com/rog/catalog/product/view/id/12232",
        "specs": {
            "cpu": "AMD Ryzen 5 40 Processor",
            "gpu": "AMD Radeon Graphics",
            "ram": "16GB LPDDR5 onboard",
            "storage": "512GB M.2 NVMe PCIe 3.0 SSD",
            "display": "15.6-inch FHD (1920 x 1080), 60Hz, 250 nits",
        },
    },
    "90NB17T1-M000B0-RF": {
        "model_number": "X1504VAP-IN009WS",
        "source_url": "https://in.store.asus.com/asus-vivobook-15-x1504vap-in009ws-intel-core-student-laptop.html",
        "specs": {
            "cpu": "Intel Core 5 Processor 120U",
            "gpu": "Intel Graphics",
            "ram": "16GB DDR5 SO-DIMM, upgradeable to 32GB",
            "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
            "display": "15.6-inch FHD (1920 x 1080), 60Hz, 250 nits",
        },
    },
    "90PT03W1-M00FP0-RF": {
        "model_number": "V470VA-KWPE005WS",
        "source_url": "https://in.store.asus.com/rog/catalog/product/view/id/10822",
        "specs": {
            "cpu": "Intel Core i5-13420H",
            "gpu": "Intel UHD Graphics",
            "ram": "16GB DDR5 SO-DIMM, expandable to 32GB",
            "storage": "1TB M.2 NVMe PCIe 4.0 SSD",
            "display": "27-inch FHD (1920 x 1080), 100Hz, 300 nits",
        },
    },
    "90NB16E2-M009P0-RF": {
        "model_number": "M3407HA-LY751WS",
        "source_url": "https://in.store.asus.com/rog/catalog/product/view/id/12450",
        "specs": {
            "cpu": "AMD Ryzen 7 260 Processor",
            "gpu": "AMD Radeon 780M Graphics",
            "ram": "16GB DDR5 onboard, expandable to 32GB",
            "storage": "1TB M.2 NVMe PCIe 4.0 SSD",
            "display": "14-inch FHD+ (1920 x 1200), 60Hz, 300 nits",
        },
    },
    "90PT03X1-M05KV0-RF": {
        "model_number": "V440VA-TWPD017WS",
        "source_url": "https://in.store.asus.com/all-in-one-asus-aio-v440va-twpd017ws-refurbished-all-in-one.html",
        "specs": {
            "cpu": "Intel Core i5-13420H",
            "gpu": "Intel UHD Graphics",
            "ram": "16GB DDR5 SO-DIMM, expandable to 32GB",
            "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
            "display": "23.8-inch FHD (1920 x 1080) touchscreen, 75Hz, 250 nits",
        },
    },
    "90NB16G1-M004W0-RF": {
        "model_number": "UX3407RA-QD054WS",
        "source_url": "https://in.store.asus.com/ai-powered-light-weight-laptop-asus-zenbook-a14-ux3407ra-qd054ws-refurbished-laptop.html",
        "specs": {
            "cpu": "Snapdragon X Elite X1E 78 100",
            "gpu": "Qualcomm Adreno GPU",
            "ram": "16GB LPDDR5X onboard",
            "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
            "display": "14-inch WUXGA OLED (1920 x 1200), 60Hz, 400 nits, 600 nits HDR peak",
        },
    },
    "90NB14F3-M013L0-RF": {
        "model_number": "UX5406SA-PZ658WS",
        "source_url": "https://in.store.asus.com/asus-zenbook-s-14-ux5406sa-pz658ws-oled-touchscreen-copilot-pc.html",
        "specs": {
            "cpu": "Intel Core Ultra 5 226V",
            "gpu": "Intel Arc Graphics",
            "ram": "16GB LPDDR5X memory on package",
            "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
            "display": "14-inch 3K OLED touchscreen (2880 x 1800), 120Hz, 400 nits, 500 nits HDR peak, 100% DCI-P3",
        },
    },
    "90PT0455-M00CW0-RF": {
        "model_number": "VM670KA-WPF004WS",
        "source_url": "https://in.store.asus.com/rog/catalog/product/view/id/11953",
        "specs": {
            "cpu": "AMD Ryzen AI 7 350 Processor",
            "gpu": "AMD Radeon 860M",
            "ram": "16GB DDR5 SO-DIMM, expandable to 64GB",
            "storage": "1TB M.2 NVMe PCIe 4.0 SSD",
            "display": "27-inch FHD (1920 x 1080) touchscreen, 75Hz, 300 nits, 100% sRGB",
        },
    },
    "90NB14W3-M02E60-RF": {
        "model_number": "UX3405CA-QL1691WS",
        "source_url": "https://in.store.asus.com/rog/catalog/product/view/id/12865",
        "specs": {
            "cpu": "Intel Core Ultra 9 285H",
            "gpu": "Intel Arc Graphics",
            "ram": "16GB LPDDR5X onboard",
            "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
            "display": "14-inch FHD+ OLED touchscreen (1920 x 1200), 60Hz, 400 nits, 500 nits HDR peak",
        },
    },
    "90NB1681-M00650-RF": {
        "model_number": "S3407VA-LY075WS",
        "source_url": "https://in.store.asus.com/rog/catalog/product/view/id/11431",
        "specs": {
            "cpu": "Intel Core 5 210H",
            "gpu": "Intel UHD Graphics",
            "ram": "16GB DDR5 (8GB onboard + 8GB SO-DIMM), expandable to 24GB",
            "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
            "display": "14-inch WUXGA (1920 x 1200), 60Hz, 300 nits",
        },
    },
    "90NB14Y1-M004N0-RF": {
        "model_number": "TP3407SA-QL025WS",
        "source_url": "https://in.store.asus.com/asus-vivobook-14-flip-oled-tp3407sa-ql025ws-copilot-pc.html",
        "specs": {
            "cpu": "Intel Core Ultra 7 256V",
            "gpu": "Intel Arc Graphics",
            "ram": "16GB LPDDR5X memory on package",
            "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
            "display": "14-inch WUXGA OLED touchscreen (1920 x 1200), 60Hz, 400 nits, 500 nits HDR peak",
        },
    },

    # Additional archived listings: exact model + refurbished part-number pairs
    "90NB16J1-M003B0-RF": {
        "model_number": "S3407CA-LY060WS",
        "source_url": "https://in.store.asus.com/ai-powered-light-weight-laptop-asus-vivobook-s14-s3407ca-ly060ws-refurbished-laptop.html",
        "specs": {
                  "cpu": "Intel Core Ultra 5 225H",
                  "gpu": "Intel Graphics",
                  "ram": "16GB DDR5 onboard, expandable to 32GB",
                  "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
                  "display": "14-inch WUXGA (1920 x 1200) IPS, 60Hz, 300 nits"
        },
    },
    "90NR0M53-M00680-RF": {
        "model_number": "GA403WR-QS123WS",
        "source_url": "https://in.store.asus.com/rog/gaming-laptop-rog-zephyrus-g14-ga403wr-qs123ws-refurbished-laptop.html",
        "specs": {
                  "cpu": "AMD Ryzen AI 9 HX 370",
                  "gpu": "NVIDIA GeForce RTX 5070 Ti Laptop GPU 12GB GDDR7",
                  "ram": "32GB LPDDR5X 8000MHz onboard",
                  "storage": "2TB PCIe 4.0 NVMe M.2 SSD",
                  "display": "14-inch 3K OLED (2880 x 1800), 120Hz, 500 nits"
        },
    },
    "90NB14W3-M01H50-RF": {
        "model_number": "UX3405CA-QL1014WS",
        "source_url": "https://in.store.asus.com/asus-zenbook-14-ux3405ca-ql1014ws-oled-touchscreen-ai-laptop.html",
        "specs": {
                  "cpu": "Intel Core Ultra 5 225H",
                  "gpu": "Intel Arc Graphics",
                  "ram": "16GB LPDDR5X onboard",
                  "storage": "1TB M.2 NVMe PCIe 4.0 SSD",
                  "display": "14-inch FHD+ (1920 x 1200) OLED touchscreen, 60Hz, 400 nits, 500 nits HDR peak"
        },
    },
    "90NR0L81-M00710-RF": {
        "model_number": "G635LX-RW158WS",
        "source_url": "https://in.store.asus.com/gaming-laptop-rog-strix-scar-16-g635lx-rw158ws-refurbished-laptop.html",
        "specs": {
                  "cpu": "Intel Core Ultra 9 275HX",
                  "gpu": "NVIDIA GeForce RTX 5090 Laptop GPU 24GB GDDR7, 175W",
                  "ram": "32GB DDR5-5600 SO-DIMM, expandable to 64GB",
                  "storage": "2TB PCIe 4.0 NVMe M.2 SSD",
                  "display": "16-inch 2.5K Mini LED ROG Nebula HDR, 240Hz, 1200 nits"
        },
    },
    "90NR0MZ6-M009N0-RF": {
        "model_number": "FX607VJB-RL179WS",
        "source_url": "https://in.store.asus.com/gaming-laptop-asus-tuf-gaming-f16-fx607vjb-rl179ws-refurbished-laptop.html",
        "specs": {
                  "cpu": "Intel Core 5 210H",
                  "gpu": "NVIDIA GeForce RTX 3050 Laptop GPU 6GB GDDR6, 65W",
                  "ram": "16GB DDR5-5600 SO-DIMM, expandable to 64GB",
                  "storage": "512GB PCIe 4.0 NVMe M.2 SSD",
                  "display": "16-inch WUXGA (1920 x 1200), 144Hz, 300 nits"
        },
    },
    "90NB14I2-M00070-RF": {
        "model_number": "E1504FA-BQ2490WS",
        "source_url": "https://in.store.asus.com/student-laptop-asus-vivobook-go-15-e1504fa-bq2490ws-refurbished-laptop.html",
        "specs": {
                  "cpu": "AMD Ryzen 5 7520U",
                  "gpu": "AMD Radeon Graphics",
                  "ram": "16GB LPDDR5 onboard",
                  "storage": "512GB M.2 NVMe PCIe 3.0 SSD",
                  "display": "15.6-inch FHD (1920 x 1080), 60Hz, 250 nits"
        },
    },
    "90NB15H3-M006K0-RF": {
        "model_number": "M1407KA-LY131WS",
        "source_url": "https://in.store.asus.com/amd-ai-powered-light-weight-laptop-asus-vivobook-14-m1407ka-ly131ws-refurbished-laptop.html",
        "specs": {
                  "cpu": "AMD Ryzen AI 5 330",
                  "gpu": "AMD Radeon Graphics",
                  "ram": "16GB DDR5 onboard, expandable to 32GB",
                  "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
                  "display": "14-inch WUXGA (1920 x 1200), 60Hz, 300 nits"
        },
    },
    "90NR0KX7-M00330-RF": {
        "model_number": "G614PH-RV073WS",
        "source_url": "https://in.store.asus.com/rog/gaming-laptop-rog-strix-g16-g614ph-rv073ws.html",
        "specs": {
                  "cpu": "AMD Ryzen 9 8940HX",
                  "gpu": "NVIDIA GeForce RTX 5050 Laptop GPU 8GB GDDR7",
                  "ram": "16GB DDR5-5200 SO-DIMM, expandable to 64GB",
                  "storage": "1TB PCIe NVMe SSD",
                  "display": "16-inch WUXGA (1920 x 1200), 165Hz, 300 nits"
        },
    },
    "90NB10W1-M00SK0-RF": {
        "model_number": "TP3402VAO-LZ619WS",
        "source_url": "https://in.store.asus.com/2-in-1-laptop-asus-vivobook-s14-flip-tp3402vao-lz619ws.html",
        "specs": {
                  "cpu": "Intel Core i5-13420H",
                  "gpu": "Intel UHD Graphics",
                  "ram": "16GB DDR4 (8GB onboard + 8GB SO-DIMM), expandable to 24GB",
                  "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
                  "display": "14-inch WUXGA (1920 x 1200) touchscreen, 60Hz, 300 nits"
        },
    },
    "90NB1582-M006U0-RF": {
        "model_number": "X1407CA-LY1581WS",
        "source_url": "https://in.store.asus.com/intel-ai-powered-light-weight-laptop-asus-vivobook-14-x1407ca-ly1581ws.html",
        "specs": {
                  "cpu": "Intel Core Ultra 5 225H",
                  "gpu": "Intel Graphics",
                  "ram": "16GB DDR5 onboard, expandable to 32GB",
                  "storage": "1TB M.2 NVMe PCIe 4.0 SSD",
                  "display": "14-inch WUXGA (1920 x 1200), 60Hz, 300 nits"
        },
    },
    "90NB16J2-M00330-RF": {
        "model_number": "S3407CA-LY057WS",
        "source_url": "https://in.store.asus.com/rog/catalog/product/view/id/10978",
        "specs": {
                  "cpu": "Intel Core Ultra 5 225H",
                  "gpu": "Intel Graphics",
                  "ram": "16GB DDR5 onboard, expandable to 32GB",
                  "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
                  "display": "14-inch WUXGA (1920 x 1200), 60Hz, 300 nits"
        },
    },
    "90NR0MD1-M000M0-RF": {
        "model_number": "FA608PP-QT014WS",
        "source_url": "https://in.store.asus.com/gaming-laptop-asus-tuf-gaming-a16-fa608pp-qt014ws-refurbished-laptop.html",
        "specs": {
                  "cpu": "AMD Ryzen 9 8940HX",
                  "gpu": "NVIDIA GeForce RTX 5070 Laptop GPU 8GB GDDR7, 115W",
                  "ram": "16GB DDR5-5200 SO-DIMM, expandable to 64GB",
                  "storage": "1TB PCIe 4.0 NVMe M.2 SSD",
                  "display": "16-inch 2.5K (2560 x 1600), 165Hz, 400 nits"
        },
    },
    "90NB16T2-M00660-RF": {
        "model_number": "M3607KA-SH099WS",
        "source_url": "https://in.store.asus.com/amd-ai-powered-light-weight-laptop-asus-vivobook-s16-m3607ka-sh099ws.html",
        "specs": {
                  "cpu": "AMD Ryzen AI 5 330",
                  "gpu": "AMD Radeon Graphics",
                  "ram": "16GB DDR5 onboard, expandable to 32GB",
                  "storage": "1TB M.2 NVMe PCIe 4.0 SSD",
                  "display": "16-inch FHD+ (1920 x 1200) OLED, 60Hz, 300 nits, 500 nits HDR peak"
        },
    },
    "90NB16T2-M007Z0-RF": {
        "model_number": "M3607KA-SH115WS",
        "source_url": "https://in.store.asus.com/asus-vivobook-s16-m3607ka-sh115ws-oled-ai-laptop-refurbished-laptop.html",
        "specs": {
                  "cpu": "AMD Ryzen AI 5 330",
                  "gpu": "AMD Radeon Graphics",
                  "ram": "16GB DDR5 onboard, expandable to 32GB",
                  "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
                  "display": "16-inch FHD+ (1920 x 1200) OLED, 60Hz, 300 nits"
        },
    },
    "90NB10J2-M021Z0-RF": {
        "model_number": "X1504VA-NJ546WS",
        "source_url": "https://in.store.asus.com/light-weight-laptop-asus-vivobook-15-x1504va-nj546ws.html",
        "specs": {
                  "cpu": "Intel Core i5-1335U",
                  "gpu": "Intel Iris Xe Graphics",
                  "ram": "16GB DDR4 (8GB onboard + 8GB SO-DIMM), expandable to 24GB",
                  "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
                  "display": "15.6-inch FHD (1920 x 1080), 60Hz, 250 nits"
        },
    },
    "90NB14G2-M00010-RF": {
        "model_number": "X1504VA-NJ320WS",
        "source_url": "https://in.store.asus.com/light-weight-laptop-asus-vivobook-15-x1504va-nj320ws-010.html",
        "specs": {
                  "cpu": "Intel Core i3-1315U",
                  "gpu": "Intel UHD Graphics",
                  "ram": "8GB DDR4 onboard, expandable to 24GB",
                  "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
                  "display": "15.6-inch FHD (1920 x 1080), 60Hz, 250 nits"
        },
    },
    "90NB13Y2-M00TS0-RF": {
        "model_number": "X1504VAP-NJ2861WS",
        "source_url": "https://in.store.asus.com/light-weight-laptop-asus-vivobook-15-x1504vap-nj2861ws.html",
        "specs": {
                  "cpu": "Intel Core 5 120U",
                  "gpu": "Intel Graphics",
                  "ram": "8GB DDR4 onboard, expandable to 24GB",
                  "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
                  "display": "15.6-inch FHD (1920 x 1080), 60Hz, 250 nits"
        },
    },
    "90NB1842-M006E0-RF": {
        "model_number": "M1502NAQ-BQ119WS",
        "source_url": "https://in.store.asus.com/rog/asus-vivobook-15-m1502naq-bq119ws-amd-ryzen-laptop-html.html",
        "specs": {
                  "cpu": "AMD Ryzen 5 150",
                  "gpu": "AMD Radeon Graphics",
                  "ram": "16GB DDR5 (8GB onboard + 8GB SO-DIMM), expandable to 24GB",
                  "storage": "512GB PCIe NVMe SSD",
                  "display": "15.6-inch FHD (1920 x 1080), 60Hz, 250 nits"
        },
    },
    "90NB14Y1-M00D90-RF": {
        "model_number": "TP3407SA-SG183WS",
        "source_url": "https://in.store.asus.com/asus-vivobook-14-flip-tp3407sa-sg183ws-oled-touchscreen-copilot-pc.html",
        "specs": {
                  "cpu": "Intel Core Ultra 7 256V",
                  "gpu": "Intel Arc Graphics",
                  "ram": "16GB LPDDR5X memory on package",
                  "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
                  "display": "14-inch FHD+ (1920 x 1200) OLED touchscreen, 60Hz, 300 nits"
        },
    },
    "90NB13U2-M00MD0-RF": {
        "model_number": "X1404VAP-EB1541WS",
        "source_url": "https://in.store.asus.com/light-weight-laptop-asus-vivobook-14-x1404vap-eb1541ws.html",
        "specs": {
                  "cpu": "Intel Core 5 120U",
                  "gpu": "Intel Graphics",
                  "ram": "16GB DDR5 (8GB onboard + 8GB SO-DIMM), expandable to 24GB",
                  "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
                  "display": "14-inch FHD (1920 x 1080) IPS, 60Hz, 250 nits, 45% NTSC"
        },
    },
    "90NB13U2-M00MF0-RF": {
        "model_number": "X1404VAP-EB1521WS",
        "source_url": "https://in.store.asus.com/light-weight-laptop-asus-vivobook-14-x1404vap-eb1521ws.html",
        "specs": {
                  "cpu": "Intel Core 5 120U",
                  "gpu": "Intel Graphics",
                  "ram": "8GB DDR5 onboard, expandable to 24GB",
                  "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
                  "display": "14-inch FHD (1920 x 1080) IPS, 60Hz, 250 nits, 45% NTSC"
        },
    },
    "90NB1832-M003R0-RF": {
        "model_number": "M1605NAQ-MB095WS",
        "source_url": "https://in.store.asus.com/asus-vivobook-16-m1605naq-mb095ws-amd-ryzen-student-laptop.html",
        "specs": {
                  "cpu": "AMD Ryzen 5 150",
                  "gpu": "AMD Radeon Graphics",
                  "ram": "16GB DDR5 (8GB onboard + 8GB SO-DIMM), expandable to 24GB",
                  "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
                  "display": "16-inch FHD+ (1920 x 1200), 60Hz, 300 nits"
        },
    },
    "90NB16P1-M00250-RF": {
        "model_number": "M3407KA-SF044WS",
        "source_url": "https://in.store.asus.com/asus-vivobook-s14-m3407ka-sf044ws-copilot-pc.html",
        "specs": {
                  "cpu": "AMD Ryzen AI 5 330",
                  "gpu": "AMD Radeon Graphics",
                  "ram": "16GB DDR5 onboard, expandable to 32GB",
                  "storage": "512GB M.2 NVMe PCIe 4.0 SSD",
                  "display": "14-inch WUXGA (1920 x 1200) OLED, 60Hz, 300 nits"
        },
    },
    "90NR0MZ6-M00BS0-RF": {
        "model_number": "FX607VJB-RL215WS",
        "source_url": "https://in.store.asus.com/gaming-laptop-asus-tuf-gaming-f16-fx607vjb-rl215ws.html",
        "specs": {
                  "cpu": "Intel Core 5 210H",
                  "gpu": "NVIDIA GeForce RTX 3050 Laptop GPU 6GB GDDR6, 65W",
                  "ram": "16GB DDR5-5600 SO-DIMM, expandable to 64GB",
                  "storage": "1TB PCIe 4.0 NVMe M.2 SSD",
                  "display": "16-inch WUXGA (1920 x 1200), 144Hz, 300 nits"
        },
    },
}


def official_product_page_candidates(
    product_url: str | None,
    part_number: str | None = None,
) -> list[str]:
    """Try exact ASUS SKU pages plus the matching standard Store SKU URL."""
    candidates = []
    exact_url = ASUS_EXACT_STORE_SPEC_URLS.get(str(part_number or "").strip().upper())
    if exact_url and trusted_product_url(exact_url):
        candidates.append(exact_url)
    if not trusted_product_url(product_url):
        return candidates
    parsed = urlparse(str(product_url))
    paths = [parsed.path]
    retail_path = re.sub(
        r"-refurbished-(?:laptop|all-in-one|desktop|aio)\.html$",
        ".html",
        parsed.path,
        flags=re.I,
    )
    if retail_path != parsed.path:
        paths.append(retail_path)

    for path in paths:
        for candidate_path in (path, path if path.startswith("/rog/") else f"/rog{path}"):
            url = f"https://{parsed.netloc}{candidate_path}"
            if url not in candidates:
                candidates.append(url)
    return candidates


def parse_official_product_page(
    html: str,
    expected_part_number: str,
    expected_model_number: str | None,
) -> tuple[dict[str, str], str | None]:
    soup = BeautifulSoup(html, "html.parser")
    page_text = soup.get_text("\n", strip=True)
    upper_text = page_text.upper()

    # ASUS lists the non-refurbished retail part number on its standard product
    # page. Matching the exact base P/N plus exact model is still an SKU-level
    # identity check; the "-RF" suffix is only the refurbishment marker.
    expected_base_part = normalize_part_number(expected_part_number)
    if not expected_base_part or expected_base_part not in upper_text:
        raise ValueError("Official ASUS page did not contain the exact refurbished part number (matching base part number).")
    if expected_model_number and expected_model_number.upper() not in upper_text:
        raise ValueError("Official ASUS page did not contain the exact model number.")

    specs = parse_labeled_specs(page_text)
    if not specs:
        specs = extract_specs_from_text(page_text)
    included_benefit = extract_included_benefit(page_text)
    return specs, included_benefit



PUBLIC_SPEC_KEYS = {
    "operating system": "os",
    "processor": "cpu",
    "graphics": "gpu",
    "neural processor": "npu",
    "display": "display",
    "memory": "ram",
    "storage": "storage",
    "expansion slots (includes used)": "expansion_slots",
    "i/o ports": "ports",
    "keyboard & touchpad": "keyboard",
    "keyboard and touchpad": "keyboard",
    "camera": "camera",
    "audio": "audio",
    "network and communication": "network",
    "battery": "battery",
    "power supply": "power",
    "weight": "weight",
    "dimensions (w x d x h)": "dimensions",
    "built-in apps": "built_in_apps",
    "myasus features": "myasus_features",
    "exclusive subscription offers": "subscription_offers",
    "microsoft office": "office",
    "military grade": "military_grade",
    "ecolabels & compliances": "compliance",
    "security": "security",
    "included in the box": "in_the_box",
    "additional features": "additional_features",
    "top case-material": "chassis_material",
    "color": "color",
    "color gamut": "color_gamut",
    "refresh rate": "refresh_rate",
    "touchpad": "touchpad",
    "bluetooth": "bluetooth",
}
PUBLIC_SPEC_LABELS = set(PUBLIC_SPEC_KEYS) | {"disclaimer"}


def model_family(model_number: str | None) -> str | None:
    if not model_number:
        return None
    return model_number.split("-", 1)[0].strip().upper() or None


def public_page_lines(html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    return [" ".join(line.split()).strip() for line in soup.get_text("\n").splitlines() if line.strip()]


def values_for_public_field(lines: list[str], label: str, start_after: int) -> list[str]:
    target = normalize_label(label)
    start = next(
        (i for i in range(start_after + 1, len(lines)) if normalize_label(lines[i]) == target),
        None,
    )
    if start is None:
        return []
    end = next(
        (i for i in range(start + 1, len(lines))
         if normalize_label(lines[i]) in PUBLIC_SPEC_LABELS),
        len(lines),
    )
    values = lines[start + 1:end]
    if target == "memory":
        values = [
            value for value in values
            if not value.lower().startswith("max total system memory up to")
        ]
    return [value for value in values if value]


def select_variant_value(values: list[str], variants: list[str], variant_index: int) -> str | None:
    cleaned = [" ".join(value.split()).strip() for value in values if value.strip()]
    if not cleaned:
        return None
    if len(cleaned) == len(variants):
        return cleaned[variant_index]
    unique = list(dict.fromkeys(cleaned))
    if len(unique) == 1:
        return unique[0]
    return None


def parse_asus_public_spec_page(html: str, expected_model_number: str) -> dict[str, str]:
    """Read the exact model column; ambiguous multi-configuration fields stay blank."""
    expected_family = model_family(expected_model_number)
    if not expected_family:
        raise ValueError("No ASUS model family could be extracted.")
    lines = public_page_lines(html)
    model_header = next(
        (i for i, line in enumerate(lines) if normalize_label(line) == "model"),
        None,
    )
    if model_header is None:
        raise ValueError("ASUS Tech Specs page has no Model table.")

    variants = []
    for line in lines[model_header + 1:]:
        candidate = line.strip().upper()
        if re.fullmatch(r"[A-Z0-9]{5,12}", candidate) and re.search(r"\d", candidate):
            variants.append(candidate)
        elif variants:
            break
    if expected_family not in variants:
        raise ValueError("ASUS Tech Specs page does not list the expected model variant.")

    variant_index = variants.index(expected_family)
    specs: dict[str, str] = {}
    for label, key in PUBLIC_SPEC_KEYS.items():
        values = values_for_public_field(lines, label, model_header)
        value = select_variant_value(values, variants, variant_index)
        if value:
            # Keep the actual ASUS field wording and useful detail; the Discord
            # formatter groups these fields into readable sections later.
            specs[key] = value[:900]
    if not specs:
        raise ValueError("ASUS Tech Specs page contained no unambiguous fields for this model.")
    for key, value in display_attributes_from_text(specs.get("display")).items():
        specs.setdefault(key, value)
    return specs


def parse_rog_public_spec_page(html: str, expected_model_number: str) -> dict[str, str]:
    """Extract hardware only from the exact model card on a ROG config page."""
    lines = public_page_lines(html)
    target = expected_model_number.strip().upper()
    matches = [i for i, line in enumerate(lines) if line.strip().upper() == target]
    if not matches:
        raise ValueError("ROG Tech Specs page did not contain the exact model number.")

    start = matches[0]
    end = next(
        (i for i in range(start + 1, len(lines))
         if re.fullmatch(r"[A-Z0-9]{3,12}-[A-Z0-9]{3,15}", lines[i].strip().upper())),
        len(lines),
    )
    specs = extract_specs_from_text(" ".join(lines[start + 1:end]))
    specs = {key: specs[key] for key in ("cpu", "gpu", "ram", "storage", "display") if key in specs}
    # ROG product-card markup can leave isolated trademark glyphs and double spaces.
    specs = {
        key: " ".join(re.sub(r"[®™]", "", value).split())
        for key, value in specs.items()
    }
    if not specs:
        raise ValueError("ROG Tech Specs page contained no readable specs for the exact model.")
    for key, value in display_attributes_from_text(specs.get("display")).items():
        specs.setdefault(key, value)
    return specs



def verified_public_specs(
    cached: dict,
    model_number: str | None,
    part_number: str | None = None,
) -> dict[str, str]:
    """Return public specs only after the exact model and refurbished part were paired."""
    specs = cached.get("public_specs")
    if (
        not model_number
        or cached.get("public_verified_model") != model_number
        or not isinstance(specs, dict)
    ):
        return {}
    if part_number is not None and (
        cached.get("public_verified_part_number") != str(part_number).strip()
        or cached.get("public_sku_identity_verified") is not True
    ):
        return {}
    return specs


def exact_sku_reference(
    product: dict,
    model_number: str | None,
) -> dict | None:
    """Return an ASUS exact-SKU reference only for the matching part + full model."""
    part_number = str(product.get("part_number") or "").strip().upper()
    record = ASUS_VERIFIED_SKU_SPECS.get(part_number)
    if not record or not model_number or record.get("model_number") != model_number:
        return None
    return record


def verified_exact_sku_specs(product: dict, model_number: str | None) -> dict[str, str]:
    record = exact_sku_reference(product, model_number)
    specs = record.get("specs") if isinstance(record, dict) else None
    return dict(specs) if isinstance(specs, dict) else {}


def verified_official_specs(
    cached: dict,
    part_number: str | None,
    model_number: str | None,
) -> dict[str, str]:
    """Return cached refurbished-page specs only for the exact part and model."""
    specs = cached.get("official_specs")
    if (
        cached.get("verified_part_number") != str(part_number or "").strip()
        or cached.get("verified_model_number") != model_number
        or not isinstance(specs, dict)
    ):
        return {}
    return specs


def should_fetch_public_page(
    cached: dict,
    expected_model_number: str,
    now: datetime,
    expected_part_number: str | None = None,
) -> bool:
    # Incomplete data must respect the six-hour failure cooldown even when
    # the parser version changes. A complete, recent record needs no retry.
    same_model = cached.get("public_verified_model") == expected_model_number
    same_part = (
        expected_part_number is None
        or cached.get("public_verified_part_number") == expected_part_number
    )
    fetched_at = parse_time(cached.get("public_fetched_at"))
    if same_model and same_part and fetched_at:
        age = (now - fetched_at).total_seconds()
        cached_specs = cached.get("public_specs")
        core_complete = isinstance(cached_specs, dict) and all(
            str(cached_specs.get(key) or "").strip() for key in CORE_SPEC_KEYS
        )
        refresh_due = age >= REFRESH_DAYS * 86400 or not core_complete
        if not refresh_due:
            return False
        attempted_at = parse_time(cached.get("public_last_attempt_at"))
        if attempted_at and (now - attempted_at) < timedelta(hours=FAILED_RETRY_HOURS):
            return False
        return True
    attempted_at = parse_time(cached.get("public_last_attempt_at"))
    if attempted_at and (now - attempted_at) < timedelta(hours=FAILED_RETRY_HOURS):
        return False
    return True


def public_spec_url(product: dict, expected_model_number: str) -> str | None:
    family = model_family(expected_model_number)
    if not family:
        return None
    if family in ASUS_PUBLIC_ROG_PAGES:
        base_part = re.sub(r"-RF$", "", str(product.get("part_number") or "").strip(), flags=re.I)
        if not base_part:
            return None
        return ASUS_PUBLIC_ROG_PAGES[family] + "?config=" + base_part
    return ASUS_PUBLIC_SPEC_PAGES.get(family)


def parse_asus_where_to_buy_specs(
    html: str,
    expected_model_number: str,
    expected_part_number: str,
) -> dict[str, str]:
    """Read specs only from a single ASUS where-to-buy row with exact model + base part."""
    expected_model = str(expected_model_number or "").strip().upper()
    expected_part = re.sub(
        r"-RF$",
        "",
        str(expected_part_number or "").strip().upper(),
    )
    if not expected_model or not expected_part:
        raise ValueError("Exact model and refurbished part number are required.")

    soup = BeautifulSoup(html, "html.parser")
    candidates = []
    for node in soup.find_all(("tr", "article", "li", "div", "section")):
        text = " ".join(node.get_text(" ", strip=True).upper().split())
        has_spec_labels = any(
            marker in text
            for marker in (
                "OPERATING SYSTEM:",
                "PROCESSOR:",
                "GRAPHICS:",
                "DISPLAY:",
                "MEMORY:",
                "STORAGE:",
            )
        )
        if (
            expected_model in text
            and expected_part in text
            and has_spec_labels
            and len(text) <= 5000
        ):
            candidates.append((len(text), node))
    if not candidates:
        raise ValueError(
            "ASUS Where to Buy page did not contain the exact model and refurbished part-number pair."
        )

    # Prefer the smallest shared row/card so a neighbour's configuration can
    # never bleed into this SKU's parsed fields.
    node = min(candidates, key=lambda item: item[0])[1]
    row_text = node.get_text("\n", strip=True)
    specs = parse_labeled_specs(row_text)
    if not specs:
        raise ValueError("Exact ASUS Where to Buy row contained no labelled specifications.")
    return specs


ASUS_OUTLET_INDEX_URL = "https://www.asus.com/in/deals/outlet/"


def verify_outlet_sku_identity(
    product: dict,
    model_number: str,
    session: requests.Session,
    page_cache: dict[str, tuple[str | None, str | None]],
) -> bool:
    """Require ASUS's own outlet catalogue to pair this exact model and refurb part."""
    part_number = str(product.get("part_number") or "").strip().upper()
    expected_model = str(model_number or "").strip().upper()
    if not part_number or not expected_model:
        return False

    if ASUS_OUTLET_INDEX_URL not in page_cache:
        try:
            response = session.get(
                ASUS_OUTLET_INDEX_URL,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "text/html,application/xhtml+xml",
                    "Accept-Language": "en-IN,en;q=0.9",
                },
                timeout=25,
            )
            response.raise_for_status()
            if urlparse(response.url).hostname not in ALLOWED_PUBLIC_HOSTS:
                raise ValueError("ASUS outlet catalogue redirected outside approved ASUS domains.")
            page_cache[ASUS_OUTLET_INDEX_URL] = (response.text, None)
        except (requests.RequestException, ValueError) as exc:
            page_cache[ASUS_OUTLET_INDEX_URL] = (None, str(exc)[:300])
        finally:
            time.sleep(REQUEST_PAUSE_SECONDS)

    html, error = page_cache[ASUS_OUTLET_INDEX_URL]
    if error or not html:
        return False

    soup = BeautifulSoup(html, "html.parser")
    # The outlet card title contains the full model suffix, while its card body
    # carries the refurbished part number. Check both inside the same card.
    for anchor in soup.find_all("a", href=True):
        anchor_text = " ".join(anchor.get_text(" ", strip=True).upper().split())
        if expected_model not in anchor_text:
            continue
        for parent in anchor.parents:
            if not getattr(parent, "get_text", None):
                continue
            block = " ".join(parent.get_text(" ", strip=True).upper().split())
            if part_number in block and expected_model in block:
                return True
            if len(block) > 3500:
                break
    return False


def public_where_to_buy_url(model_number: str) -> str | None:
    """Return the matching ASUS family Where-to-Buy page, not a guessed SKU URL."""
    family = model_family(model_number)
    explicit = ASUS_PUBLIC_WHERE_TO_BUY_PAGES.get(family or "")
    if explicit:
        return explicit
    techspec = ASUS_PUBLIC_SPEC_PAGES.get(family or "")
    if techspec:
        return techspec.replace("/techspec/", "/where-to-buy/")
    rog_spec = ASUS_PUBLIC_ROG_PAGES.get(family or "")
    if rog_spec:
        return rog_spec.replace("/spec/", "/wtb/")
    return None


def has_exact_rog_part_config(
    product: dict,
    model_number: str,
    page_url: str | None,
) -> bool:
    """A ROG page URL may prove the exact SKU only when its config is the base part."""
    if model_family(model_number) not in ASUS_PUBLIC_ROG_PAGES or not page_url:
        return False
    expected = normalize_part_number(str(product.get("part_number") or ""))
    return bool(expected and urlparse(page_url).query == f"config={expected}")


def fetch_public_specs(
    product: dict,
    cached: dict,
    model_number: str,
    now: datetime,
    session: requests.Session,
    page_cache: dict[str, tuple[str | None, str | None]],
) -> dict:
    """Use exact ASUS SKU rows first, then the matching public model-family Tech Specs."""
    page_url = public_spec_url(product, model_number)
    where_url = public_where_to_buy_url(model_number)
    if not page_url and not where_url:
        cached["public_last_error"] = "No ASUS public Tech Specs or Where to Buy mapping exists for this model family."
        return cached
    cached["public_last_attempt_at"] = now.isoformat()
    cached["public_parser_version"] = PUBLIC_PARSER_VERSION

    where_specs: dict[str, str] = {}
    where_verified = False
    if where_url:
        try:
            if where_url not in page_cache:
                where_response = session.get(
                    where_url,
                    headers={
                        "User-Agent": USER_AGENT,
                        "Accept": "text/html,application/xhtml+xml",
                        "Accept-Language": "en-IN,en;q=0.9",
                    },
                    timeout=20,
                )
                where_response.raise_for_status()
                if urlparse(where_response.url).hostname not in ALLOWED_PUBLIC_HOSTS:
                    raise ValueError("ASUS Where to Buy page redirected outside approved ASUS domains.")
                page_cache[where_url] = (where_response.text, None)
            where_html, where_error = page_cache[where_url]
            if where_error or not where_html:
                raise ValueError(where_error or "ASUS Where to Buy page returned no HTML.")
            where_specs = parse_asus_where_to_buy_specs(
                where_html, model_number, str(product.get("part_number") or "")
            )
            where_verified = bool(where_specs)
            if where_verified:
                cached["public_where_to_buy_last_error"] = None
                cached["public_where_to_buy_source_url"] = where_url
        except (requests.RequestException, ValueError) as where_exc:
            cached["public_where_to_buy_last_error"] = str(where_exc)[:300]

    # A Where-to-Buy row is itself an exact model + base part-number proof.
    # Only fall back to the outlet index when ASUS has no matching exact row.
    rog_config_verified = has_exact_rog_part_config(product, model_number, page_url)
    if not where_verified and not rog_config_verified and not verify_outlet_sku_identity(
        product, model_number, session, page_cache
    ):
        raise ValueError(
            "No exact ASUS Where-to-Buy model/part row or verified outlet SKU pair was found."
        )

    page_specs: dict[str, str] = {}
    techspec_error = None
    try:
        if page_url and page_url not in page_cache:
            response = session.get(
                page_url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "text/html,application/xhtml+xml",
                    "Accept-Language": "en-IN,en;q=0.9",
                },
                timeout=20,
            )
            response.raise_for_status()
            final_host = urlparse(response.url).hostname
            if final_host not in ALLOWED_PUBLIC_HOSTS:
                raise ValueError("ASUS public spec page redirected outside approved ASUS domains.")
            page_cache[page_url] = (response.text, None)

        if page_url:
            page_html, page_error = page_cache[page_url]
            if page_error or not page_html:
                raise ValueError(page_error or "ASUS public spec page returned no HTML.")
            if model_family(model_number) in ASUS_PUBLIC_ROG_PAGES:
                page_specs = parse_rog_public_spec_page(page_html, model_number)
            else:
                page_specs = parse_asus_public_spec_page(page_html, model_number)
    except (requests.RequestException, ValueError) as tech_exc:
        techspec_error = str(tech_exc)[:300]
        # Exact SKU row data remains valid even when ASUS has a stale or
        # differently named family Tech Specs page (for example QA vs RA).
        if not where_verified and not rog_config_verified:
            raise

    # Exact Where-to-Buy SKU values override model-family options.
    page_specs.update(where_specs)
    cached.update({
        "public_source_url": where_url if where_verified and where_url else page_url,
        "public_where_to_buy_source_url": where_url if where_verified else None,
        "public_techspec_source_url": page_url,
        "public_techspec_last_error": techspec_error,
        "public_verified_model": model_number,
        "public_verified_part_number": str(product.get("part_number") or "").strip(),
        "public_sku_identity_verified": True,
        "public_where_to_buy_verified": where_verified,
        "public_fetched_at": now.isoformat(),
        "public_last_error": None,
        "public_specs": page_specs,
    })
    time.sleep(REQUEST_PAUSE_SECONDS)
    return cached


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def should_fetch_page(
    cached: dict,
    product_url: str | None,
    part_number: str,
    model_number: str | None,
    now: datetime,
) -> bool:
    if not trusted_product_url(product_url):
        return False

    if cached.get("official_parser_version") != OFFICIAL_PARSER_VERSION:
        return True

    same_source = cached.get("source_url") in official_product_page_candidates(product_url, part_number)
    same_part = cached.get("verified_part_number") == part_number
    same_model = cached.get("verified_model_number") == model_number
    fetched_at = parse_time(cached.get("fetched_at"))
    if same_source and same_part and same_model and fetched_at:
        age = (now - fetched_at).total_seconds()
        cached_specs = cached.get("official_specs")
        core_complete = isinstance(cached_specs, dict) and all(
            str(cached_specs.get(key) or "").strip() for key in CORE_SPEC_KEYS
        )
        refresh_due = age >= REFRESH_DAYS * 86400 or not core_complete
        if not refresh_due:
            return False
        attempted_at = parse_time(cached.get("last_attempt_at"))
        if attempted_at and (now - attempted_at) < timedelta(hours=FAILED_RETRY_HOURS):
            return False
        return True

    attempted_at = parse_time(cached.get("last_attempt_at"))
    if attempted_at and (now - attempted_at) < timedelta(hours=FAILED_RETRY_HOURS):
        return False
    return True


def fetch_official_specs(
    product: dict,
    cached: dict,
    now: datetime,
    session: requests.Session,
) -> dict:
    part_number = str(product.get("part_number") or "").strip()
    model_number = extract_model_number(str(product.get("name") or ""), product.get("url"))
    product_url = product.get("url")
    if not part_number or not trusted_product_url(product_url):
        return cached

    cached["last_attempt_at"] = now.isoformat()
    cached["official_parser_version"] = OFFICIAL_PARSER_VERSION
    errors = []
    for candidate_url in official_product_page_candidates(product_url, part_number):
        try:
            response = session.get(
                candidate_url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "text/html,application/xhtml+xml",
                    "Accept-Language": "en-IN,en;q=0.9",
                    "Referer": "https://www.asus.com/in/",
                },
                timeout=20,
            )
            response.raise_for_status()
            final_host = urlparse(response.url).hostname
            if final_host not in ALLOWED_PRODUCT_HOSTS:
                raise ValueError("ASUS product page redirected outside the official ASUS Store host.")

            page_specs, included_benefit = parse_official_product_page(
                response.text,
                expected_part_number=part_number,
                expected_model_number=model_number,
            )
            cached.update({
                "source_url": candidate_url,
                "verified_part_number": part_number,
                "verified_model_number": model_number,
                "fetched_at": now.isoformat(),
                "official_parser_version": OFFICIAL_PARSER_VERSION,
                "last_error": None,
                "official_specs": page_specs,
                "included_benefit": included_benefit,
            })
            return cached
        except (requests.RequestException, ValueError) as exc:
            errors.append(f"{candidate_url}: {str(exc)[:180]}")
        finally:
            time.sleep(REQUEST_PAUSE_SECONDS)

    cached["last_error"] = " | ".join(errors)[-300:] if errors else "No candidate ASUS Store SKU URL was available."
    return cached


def main() -> None:
    snapshot = load_json(LATEST_FILE, None)
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("products"), list):
        raise SystemExit("data/latest.json is missing or invalid.")

    cache = load_json(CACHE_FILE, {})
    if not isinstance(cache, dict):
        cache = {}

    now = datetime.now(timezone.utc)
    session = requests.Session()
    enriched = 0
    partial = 0
    official_pages = 0
    verified_pages = 0
    public_pages = 0
    public_page_cache: dict[str, tuple[str | None, str | None]] = {}

    for product in snapshot["products"]:
        key = product_key(product)
        if not key:
            continue

        description = str(product.get("description") or product.get("detail_description") or "")
        base_specs = extract_specs_from_text(description, str(product.get("name") or ""))
        existing = cache.get(key, {})
        if not isinstance(existing, dict):
            existing = {}

        model_number = extract_model_number(
            str(product.get("name") or ""), product.get("url"), description
        )
        part_number = str(product.get("part_number") or "").strip()
        if should_fetch_page(existing, product.get("url"), part_number, model_number, now):
            existing = fetch_official_specs(product, existing, now, session)
            if existing.get("fetched_at") == now.isoformat():
                official_pages += 1

        if model_number:
            current_specs = {
                **base_specs,
                **verified_public_specs(existing, model_number, part_number),
                **verified_exact_sku_specs(product, model_number),
                **verified_official_specs(existing, part_number, model_number),
            }
            if any(field not in current_specs for field in ("cpu", "gpu", "ram", "storage", "display")):
                if should_fetch_public_page(existing, model_number, now, part_number):
                    previous_attempt = existing.get("public_last_attempt_at")
                    try:
                        existing = fetch_public_specs(
                            product, existing, model_number, now, session, public_page_cache
                        )
                    except (requests.RequestException, ValueError) as exc:
                        # Product-specific ASUS page gaps are expected (403s,
                        # stale family routes, or an unavailable exact SKU row).
                        # Persist this failure and continue with the next product.
                        existing["public_last_attempt_at"] = now.isoformat()
                        existing["public_parser_version"] = PUBLIC_PARSER_VERSION
                        existing["public_last_error"] = str(exc)[:300]
                    if existing.get("public_last_attempt_at") != previous_attempt:
                        public_pages += 1

        official_specs = verified_official_specs(existing, part_number, model_number)
        public_specs = verified_public_specs(existing, model_number, part_number)
        exact_reference = exact_sku_reference(product, model_number)
        exact_reference_specs = verified_exact_sku_specs(product, model_number)
        # Exact ASUS SKU data outranks family-level options; a live exact Store
        # page, when captured, remains the highest-priority source.
        specs = {**base_specs, **public_specs, **exact_reference_specs, **official_specs}
        # ASUS often publishes gamut and refresh rate inside the display field.
        # Keep that full source text and expose only values explicitly present.
        for key, value in display_attributes_from_text(specs.get("display")).items():
            specs.setdefault(key, value)
        if base_specs.get("display") and public_specs.get("display"):
            base_hz = re.search(r"(\d{2,3})\s*Hz", base_specs["display"], re.I)
            public_hz = re.search(r"(\d{2,3})\s*Hz", public_specs["display"], re.I)
            if base_hz and public_hz and base_hz.group(1) != public_hz.group(1):
                specs["display_source_conflict"] = (
                    f"ASUS outlet listing copy says {base_hz.group(1)}Hz; "
                    f"ASUS model-family Tech Specs says {public_hz.group(1)}Hz. "
                    "The values conflict, so verify the exact sub-SKU."
                )

        if existing.get("verified_part_number") == part_number and existing.get("verified_model_number") == model_number:
            spec_level = "exact_sku_page"
            spec_url = existing.get("source_url")
            spec_label = "Exact ASUS Store SKU page (base part + model verified)"
        elif exact_reference:
            spec_level = "exact_sku_reference"
            spec_url = exact_reference.get("source_url")
            spec_label = "Exact ASUS SKU reference (full model + part number matched)"
        elif public_specs:
            spec_level = "verified_model_fallback"
            spec_url = existing.get("public_source_url")
            if existing.get("public_where_to_buy_verified"):
                spec_label = (
                    "ASUS outlet exact part/model match + exact ASUS Where to Buy SKU row "
                    "+ ASUS model-family Tech Specs"
                )
            else:
                spec_label = "ASUS outlet exact part/model match + ASUS model-family Tech Specs"
        elif specs:
            spec_level = "outlet_copy_only"
            spec_url = product.get("url")
            spec_label = "Only explicit details from ASUS outlet listing copy were available"
        else:
            spec_level = "unverified"
            spec_url = None
            spec_label = "No verified hardware spec page was available"

        product["spec_source"] = {
            "level": spec_level,
            "label": spec_label,
            "url": spec_url,
            "model_number": model_number,
            "part_number": part_number,
            "urls": list(dict.fromkeys(
                url for url in (
                    spec_url,
                    exact_reference.get("source_url") if exact_reference else None,
                    existing.get("public_where_to_buy_source_url"),
                    existing.get("public_techspec_source_url"),
                )
                if url
            )),
        }
        product["specs"] = specs
        product["condition"] = "ASUS refurbished"
        if description:
            product["detail_description"] = description[:700]
        if verified_official_specs(existing, part_number, model_number) and existing.get("included_benefit"):
            product["included_benefit"] = existing["included_benefit"]
        else:
            product.pop("included_benefit", None)

        required_core_specs = ("cpu", "gpu", "ram", "storage", "display")
        core_complete = all(str(specs.get(key) or "").strip() for key in required_core_specs)
        existing.update({
            "status": "ok" if core_complete else "partial",
            "missing_core_specs": [key for key in required_core_specs if not specs.get(key)],
            "spec_source": product["spec_source"],
            "specs": specs,
            "description": description[:700] or None,
            "image_url": product.get("image_url"),
            "condition": product["condition"],
        })
        cache[key] = existing

        if core_complete:
            enriched += 1
        else:
            partial += 1
        if existing.get("verified_part_number") == part_number and existing.get("verified_model_number") == model_number:
            verified_pages += 1

    CACHE_FILE.parent.mkdir(exist_ok=True)
    CACHE_FILE.write_text(
        json.dumps(cache, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    LATEST_FILE.write_text(
        json.dumps(snapshot, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"Products with all five core specs: {enriched}")
    print(f"Products with incomplete core specs: {partial}")
    print(f"Official exact-SKU pages refreshed: {official_pages}")
    print(f"ASUS public model pages checked: {public_pages}")
    print(f"Products with a previously verified ASUS page: {verified_pages}")
    print("Exact SKU pages take priority; public ASUS pages fill only model-matched, unambiguous fields.")


if __name__ == "__main__":
    main()
