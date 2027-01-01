#!/usr/bin/env python3
"""Maintain one editable ASUS product card per product and send compact event pings."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests

LATEST_FILE = Path("data/latest.json")
EVENTS_FILE = Path("data/events.json")
MESSAGES_FILE = Path("data/discord_messages.json")
PRICE_HISTORY_FILE = Path("data/price_history.json")
PRODUCT_DETAILS_FILE = Path("data/product_details.json")
NOTIFICATION_STATUS_FILE = Path("data/notification_status.json")
OUTLET_URL = "https://www.asus.com/in/deals/outlet/"
CATEGORIES = ("vivobook", "zenbook", "tuf", "rog", "aio", "other")

EVENT_CHANNELS = {
    "new_listing": "NEW_LISTINGS_RESTOCKS",
    "restock": "NEW_LISTINGS_RESTOCKS",
    "listing_reappeared": "NEW_LISTINGS_RESTOCKS",
    "price_drop": "PRICE_DROPS",
    "price_hike": "PRICE_HIKES",
    "became_unavailable_or_notify": "UNAVAILABLE",
    "listing_removed": "UNAVAILABLE",
}
EVENT_ROLES = {
    "new_listing": "NEW_LISTINGS_RESTOCKS",
    "restock": "NEW_LISTINGS_RESTOCKS",
    "listing_reappeared": "NEW_LISTINGS_RESTOCKS",
    "price_drop": "PRICE_DROPS",
    "price_hike": "PRICE_HIKES",
}
EVENT_LABELS = {
    "new_listing": "NEW LISTING",
    "restock": "BACK IN STOCK",
    "listing_reappeared": "LISTING BACK ON OUTLET",
    "listing_removed": "REMOVED FROM OUTLET",
    "price_drop": "PRICE DROP",
    "price_hike": "PRICE INCREASE",
    "became_unavailable_or_notify": "NOW UNAVAILABLE",
}
EVENT_EMOJI = {
    "new_listing": "🆕",
    "restock": "🟢",
    "listing_reappeared": "🔄",
    "listing_removed": "⚪",
    "price_drop": "📉",
    "price_hike": "📈",
    "became_unavailable_or_notify": "⚠️",
}
UNAVAILABLE_GRACE_SECONDS = 2 * 60 * 60
REQUEST_PAUSE_SECONDS = 0.5


def validate_webhook(value: str, label: str) -> str:
    parsed = urlparse(value)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in {"discord.com", "discordapp.com"}
        or not parsed.path.startswith("/api/webhooks/")
    ):
        raise ValueError(f"Invalid Discord webhook URL configured for {label}")
    return value.rstrip("/")


def webhook_for(category: str, environ=None) -> str | None:
    env = environ if environ is not None else os.environ
    category = category if category in CATEGORIES else "other"
    value = env.get(f"DISCORD_WEBHOOK_{category.upper()}") or env.get("DISCORD_WEBHOOK_URL")
    return validate_webhook(value, category) if value else None


def event_webhook_for(event_type: str, environ=None) -> str | None:
    env = environ if environ is not None else os.environ
    key = EVENT_CHANNELS.get(event_type)
    value = env.get(f"DISCORD_WEBHOOK_{key}") if key else None
    return validate_webhook(value, key) if value else None


def role_for(category: str, environ=None) -> str | None:
    env = environ if environ is not None else os.environ
    category = category if category in CATEGORIES else "other"
    role_id = env.get(f"DISCORD_ROLE_{category.upper()}", "").strip()
    return role_id if role_id.isdigit() else None


def event_role_for(event_type: str, environ=None) -> str | None:
    env = environ if environ is not None else os.environ
    key = EVENT_ROLES.get(event_type)
    role_id = env.get(f"DISCORD_ROLE_{key}", "").strip() if key else ""
    return role_id if role_id.isdigit() else None

def discord_configuration_status(environ=None) -> list[dict]:
    """Report routing readiness without ever printing secret values."""
    env = environ if environ is not None else os.environ
    results = []

    for category in CATEGORIES:
        try:
            webhook = webhook_for(category, env)
            webhook_state = "valid" if webhook else "missing"
        except ValueError:
            webhook_state = "invalid"
        role_state = "numeric ID configured" if role_for(category, env) else "missing/invalid"
        results.append({
            "destination": f"#{category}",
            "webhook": webhook_state,
            "role": role_state,
        })

    event_destinations = (
        ("#new-listings-restocks", "new_listing"),
        ("#price-drops", "price_drop"),
        ("#price-hikes", "price_hike"),
        ("#unavailable", "became_unavailable_or_notify"),
    )
    for destination, event_type in event_destinations:
        try:
            webhook = event_webhook_for(event_type, env)
            webhook_state = "valid" if webhook else "missing"
        except ValueError:
            webhook_state = "invalid"
        role_id = event_role_for(event_type, env)
        role_state = "numeric ID configured" if role_id else "not configured"
        results.append({
            "destination": destination,
            "webhook": webhook_state,
            "role": role_state,
        })

    return results


def log_discord_configuration(environ=None) -> None:
    for item in discord_configuration_status(environ):
        print(
            f"Discord {item['destination']}: webhook={item['webhook']}; "
            f"role={item['role']}."
        )


def money(value) -> str:
    return f"₹{value:,.0f}" if isinstance(value, (int, float)) else "Not listed"


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def elapsed_seconds(start: str | None, end: str | None = None) -> int | None:
    first = parse_time(start)
    last = parse_time(end) if end else datetime.now(timezone.utc)
    if not first or not last:
        return None
    return max(0, int((last - first).total_seconds()))


def duration(seconds: int | None) -> str:
    if seconds is None:
        return "Unknown"
    minutes = max(1, seconds // 60)
    if minutes < 60:
        return f"{minutes}m"
    hours, rem_minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours}h {rem_minutes}m" if rem_minutes else f"{hours}h"
    days, rem_hours = divmod(hours, 24)
    return f"{days}d {rem_hours}h" if rem_hours else f"{days}d"


def safe_asus_url(value: str | None) -> str | None:
    if not value:
        return None
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    return value if (
        parsed.scheme == "https"
        and (host == "asus.com" or host.endswith(".asus.com"))
    ) else None


def event_product_key(event: dict) -> str:
    return str(event.get("product_key") or (event.get("product") or {}).get("part_number") or "")


def apply_events_to_state(state: dict, product: dict, events: list[dict], checked_at: str) -> dict:
    state = dict(state or {})
    key = str(product.get("part_number") or product.get("url") or product.get("name") or "")
    current_availability = product.get("availability", "unknown")
    if not state:
        known_status = current_availability in {"available", "sold_out_or_notify"}
        state = {
            "first_seen_at": checked_at,
            "availability": current_availability,
            "status_changed_at": checked_at if known_status else None,
            "available_since": checked_at if current_availability == "available" else None,
            "unavailable_since": checked_at if current_availability == "sold_out_or_notify" else None,
            "last_transition": "baseline",
            "last_transition_at": checked_at,
        }

    for event in sorted(events, key=lambda item: item.get("checked_at", "")):
        if event_product_key(event) not in {"", key}:
            continue
        when = event.get("checked_at") or checked_at
        kind = event.get("type")
        if kind == "new_listing":
            state["first_seen_at"] = when
            state["last_transition"] = "new_listing"
            state["last_transition_at"] = when
            state["availability"] = "available"
            state["available_since"] = when
            state["unavailable_since"] = None
        elif kind == "listing_removed":
            # Catalogue removal is not proof of a sold-out inventory state.
            state["last_transition"] = "listing_removed"
            state["last_transition_at"] = when
        elif kind == "listing_reappeared":
            state["last_transition"] = "listing_reappeared"
            state["last_transition_at"] = when
        elif kind == "restock":
            previous_unavailable = state.get("unavailable_since") or state.get("status_changed_at")
            state["restocked_after_seconds"] = elapsed_seconds(previous_unavailable, when)
            state["last_transition"] = "restock"
            state["last_transition_at"] = when
            state["status_changed_at"] = when
            state["availability"] = "available"
            state["available_since"] = when
            state["unavailable_since"] = None
        elif kind == "became_unavailable_or_notify":
            previous_available = state.get("available_since") or state.get("first_seen_at")
            state["listed_for_seconds"] = elapsed_seconds(previous_available, when)
            state["last_transition"] = "unavailable"
            state["last_transition_at"] = when
            state["status_changed_at"] = when
            state["availability"] = "sold_out_or_notify"
            state["unavailable_since"] = when
        elif kind in {"price_drop", "price_hike"}:
            state["last_price_event"] = {
                "type": kind,
                "old_price_inr": event.get("old_price_inr"),
                "new_price_inr": event.get("new_price_inr"),
                "difference_inr": event.get("difference_inr"),
                "checked_at": when,
            }

    # Unknown is not the same as unavailable. Preserve the last confirmed
    # lifecycle state so a missing Buy button cannot create a false restock.
    if current_availability in {"available", "sold_out_or_notify"} and current_availability != state.get("availability"):
        previous_status = state.get("availability")
        if current_availability == "available":
            if previous_status == "sold_out_or_notify":
                previous_unavailable = state.get("unavailable_since") or state.get("status_changed_at")
                state["restocked_after_seconds"] = elapsed_seconds(previous_unavailable, checked_at)
                state["last_transition"] = "restock"
            elif previous_status not in {"available", "sold_out_or_notify"}:
                state["last_transition"] = "status_confirmed"
            state["available_since"] = checked_at
            state["unavailable_since"] = None
        else:
            if previous_status == "available":
                previous_available = state.get("available_since") or state.get("first_seen_at")
                state["listed_for_seconds"] = elapsed_seconds(previous_available, checked_at)
            state["last_transition"] = "unavailable"
            state["available_since"] = None
            state["unavailable_since"] = checked_at
        state["availability"] = current_availability
        state["status_changed_at"] = checked_at
        state["last_transition_at"] = checked_at

    state.setdefault("first_seen_at", checked_at)
    if current_availability == "available":
        state.setdefault("available_since", checked_at)
        state["unavailable_since"] = None
        state["availability"] = "available"
    elif current_availability == "sold_out_or_notify":
        state.setdefault("unavailable_since", checked_at)
        state["available_since"] = None
        state["availability"] = "sold_out_or_notify"
    return state


def current_status(product: dict, state: dict, checked_at: str) -> tuple[str, int]:
    availability = product.get("availability", "unknown")
    if product.get("missing_from_outlet"):
        missing_age = elapsed_seconds(product.get("missing_since"), checked_at)
        if missing_age is None or missing_age < UNAVAILABLE_GRACE_SECONDS:
            return "⚠️ Product Recently Removed", 0xF1C40F
        return "⚪ Not Listed • Availability Unconfirmed", 0x95A5A6
    if availability == "available":
        transition = state.get("last_transition")
        transition_age = elapsed_seconds(state.get("last_transition_at"), checked_at)
        if transition == "restock" and transition_age is not None and transition_age < UNAVAILABLE_GRACE_SECONDS:
            return "🟢 Product Back in Stock", 0x2ECC71
        if transition == "listing_reappeared" and transition_age is not None and transition_age < UNAVAILABLE_GRACE_SECONDS:
            return "🟢 Listing Back on Outlet", 0x2ECC71
        if transition == "new_listing" and transition_age is not None and transition_age < UNAVAILABLE_GRACE_SECONDS:
            return "🟢 Product Added", 0x2ECC71
        return "🟢 Product Available", 0x2ECC71
    if availability != "sold_out_or_notify":
        return "⚪ Availability Unconfirmed", 0x95A5A6

    return "❌ Product Temporarily Unavailable", 0xE74C3C


def add_field(fields: list, name: str, value, inline: bool = False) -> None:
    if value is None or str(value).strip() == "":
        return
    fields.append({
        "name": str(name)[:256],
        "value": str(value)[:1024],
        "inline": inline,
    })


def price_sparkline(observations: list[dict], limit: int = 12) -> str:
    """Render recent recorded prices as a compact text sparkline."""
    values = [
        item.get('price_inr') for item in observations[-limit:]
        if isinstance(item, dict) and isinstance(item.get('price_inr'), (int, float))
    ]
    if len(values) < 2:
        return ""
    low, high = min(values), max(values)
    if high == low:
        return "▅" * len(values)
    bars = "▁▂▃▄▅▆▇█"
    return ''.join(bars[round((value - low) / (high - low) * (len(bars) - 1))] for value in values)

def make_product_embed(
    product: dict,
    state: dict,
    checked_at: str,
    price_history: dict | None = None,
) -> dict:
    title, color = current_status(product, state, checked_at)
    name = str(product.get("name") or "ASUS refurbished product")[:256]
    url = safe_asus_url(product.get("url"))
    card_timestamp = state.get("last_transition_at") or state.get("first_seen_at") or checked_at
    price_event_time = (state.get("last_price_event") or {}).get("checked_at")
    if parse_time(price_event_time) and (
        not parse_time(card_timestamp) or parse_time(price_event_time) > parse_time(card_timestamp)
    ):
        card_timestamp = price_event_time
    embed = {
        "title": title,
        "description": f"**{name}**",
        "color": color,
        "fields": [],
        "footer": {"text": "ASUS India • Refurbished Outlet Tracker"},
        "timestamp": card_timestamp,
    }
    if url:
        embed["url"] = url

    price = product.get("price_inr")
    original = product.get("original_price_inr")
    price_text = money(price)
    if isinstance(original, (int, float)) and isinstance(price, (int, float)) and original > price:
        discount = round((original - price) / original * 100)
        price_text += f" (was {money(original)} • {discount}% off)"
    elif isinstance(original, (int, float)):
        price_text += f" (list {money(original)})"
    add_field(embed["fields"], "💰 Price", price_text)
    archived = (price_history or {}).get("products", {}).get(
        str(product.get("part_number") or product.get("url") or product.get("name") or ""), {}
    )
    if isinstance(archived, dict) and isinstance(archived.get("lowest_price_inr"), (int, float)):
        lowest = archived["lowest_price_inr"]
        observations = archived.get("observations", [])
        history_lines = [f"Lowest recorded: **{money(lowest)}**"]
        if isinstance(price, (int, float)):
            if price > lowest:
                history_lines.append(f"Current is {money(price - lowest)} above that low")
            elif price == lowest:
                history_lines.append("Current price matches the recorded low")
        if isinstance(observations, list):
            history_lines.append(f"Tracked observations: {len(observations)}")
            sparkline = price_sparkline(observations)
            if sparkline:
                history_lines.append(f"Trend (old → new): {sparkline}")
            if len(observations) > 1 and isinstance(price, (int, float)) and price == lowest:
                history_lines.append("🏆 At the lowest price recorded by this tracker")
        add_field(embed["fields"], "📉 Price History", "\n".join(history_lines))
    add_field(embed["fields"], "📦 Condition", product.get("condition") or "ASUS refurbished")
    add_field(embed["fields"], "🔗 Product Code", product.get("part_number"))
    add_field(embed["fields"], "🎟️ Includes", product.get("included_benefit"))

    specs = product.get("specs") if isinstance(product.get("specs"), dict) else {}
    missing_spec = "Not reported in the verified ASUS source for this model/part number."

    def spec_value(key: str) -> str | None:
        value = specs.get(key)
        if value is None or not str(value).strip():
            return None
        return "\n".join(
            " ".join(line.split())
            for line in str(value).splitlines()
            if line.strip()
        )

    def spec_group(items: tuple[tuple[str, str], ...]) -> str:
        lines = [
            f"{label}: {spec_value(key)}"
            for key, label in items
            if spec_value(key)
        ]
        return "\n".join(lines) if lines else missing_spec

    gpu_text = spec_value("gpu") or ""
    tgp_value = spec_value("gpu_tgp")
    if not tgp_value:
        tgp_match = re.search(
            r"(?:up to\s*)?\d{2,3}(?:\.\d+)?\s*W"
            r"(?:\s*\(\s*\d{2,3}\s*W\s*\+\s*\d{1,2}\s*W\s*\))?",
            gpu_text,
            re.I,
        )
        tgp_value = tgp_match.group(0) if tgp_match else None
    vram_value = spec_value("gpu_vram") or spec_value("vram")
    if not vram_value:
        vram_match = re.search(
            r"\b\d+(?:\.\d+)?\s*GB\s*GDDR\dX?\b",
            gpu_text,
            re.I,
        )
        vram_value = vram_match.group(0) if vram_match else None
    gpu_power_memory = []
    if tgp_value:
        gpu_power_memory.append(f"TGP / graphics power: {tgp_value}")
    if vram_value:
        gpu_power_memory.append(f"Dedicated VRAM: {vram_value}")
    add_field(embed["fields"], "⚙️ CPU", spec_value("cpu") or missing_spec, True)
    add_field(embed["fields"], "🎮 GPU", gpu_text or missing_spec, True)
    add_field(
        embed["fields"],
        "⚡ GPU TGP / VRAM",
        "\n".join(gpu_power_memory) if gpu_power_memory else missing_spec,
        True,
    )
    add_field(embed["fields"], "💾 RAM", spec_value("ram") or missing_spec, True)
    add_field(embed["fields"], "💽 Storage", spec_value("storage") or missing_spec, True)

    display_text = spec_value("display") or missing_spec
    if spec_value("display_source_conflict"):
        display_text += "\n⚠️ " + str(spec_value("display_source_conflict"))
    add_field(embed["fields"], "🖥️ Display", display_text)
    add_field(
        embed["fields"],
        "🎨 Display gamut / brightness / HDR",
        spec_group((
            ("additional_features", "ASUS additional display details"),
            ("display_details", "Display details"),
            ("display_brightness", "Brightness"),
            ("display_gamut", "Colour gamut"),
            ("hdr", "HDR support / peak brightness"),
        )),
    )
    add_field(
        embed["fields"],
        "🪟 OS & 🧠 NPU / AI",
        spec_group((
            ("os", "Operating system"),
            ("npu", "NPU"),
            ("myasus_features", "AI / MyASUS features"),
        )),
    )
    add_field(
        embed["fields"],
        "📡 Network & wireless",
        spec_group((
            ("network", "Network"),
            ("wifi", "Wi-Fi"),
            ("bluetooth", "Bluetooth"),
        )),
    )
    add_field(
        embed["fields"],
        "🔋 Battery & power",
        spec_group((("battery", "Battery"), ("power", "Power adapter"))),
    )
    add_field(
        embed["fields"],
        "🔌 Ports & expansion",
        spec_group((("ports", "I/O ports"), ("expansion_slots", "Expansion slots"))),
    )
    add_field(
        embed["fields"],
        "📷 Camera & 🔊 audio",
        spec_group((("camera", "Camera"), ("audio", "Audio / speakers"))),
    )
    add_field(
        embed["fields"],
        "⌨️ Keyboard & touchpad",
        spec_group((("keyboard", "Keyboard / touchpad"), ("touchpad", "Touchpad"))),
    )
    add_field(
        embed["fields"],
        "📐 Build & dimensions",
        spec_group((
            ("weight", "Weight"),
            ("dimensions", "Dimensions"),
            ("chassis_material", "Chassis material"),
            ("military_grade", "Durability"),
            ("color", "Colour"),
        )),
    )
    add_field(
        embed["fields"],
        "🛡️ Software & security",
        spec_group((
            ("built_in_apps", "Built-in apps"),
            ("office", "Microsoft Office"),
            ("security", "Security"),
            ("compliance", "Compliance"),
            ("in_the_box", "In the box"),
        )),
    )

    source = product.get("spec_source") if isinstance(product.get("spec_source"), dict) else {}
    source_label = source.get("label") or (
        "Spec source metadata was not recorded by the enrichment job."
    )
    source_urls = []
    for candidate in source.get("urls", []) if isinstance(source.get("urls"), list) else []:
        verified_url = safe_asus_url(candidate)
        if verified_url and verified_url not in source_urls:
            source_urls.append(verified_url)
    if not source_urls:
        source_url = safe_asus_url(source.get("url"))
        if source_url:
            source_urls.append(source_url)
    if source_urls:
        source_label += "\n" + "\n".join(source_urls)
    add_field(embed["fields"], "🔎 Spec verification", source_label)

    if product.get("missing_from_outlet"):
        missing_age = elapsed_seconds(product.get("missing_since"), checked_at)
        status_text = "Recently removed • may return shortly" if missing_age is None or missing_age < UNAVAILABLE_GRACE_SECONDS else "Not currently listed • stock unconfirmed"
        add_field(embed["fields"], "⏱️ Availability", status_text)
    elif product.get("availability") == "available":
        if state.get("last_transition") == "restock" and state.get("restocked_after_seconds") is not None:
            add_field(embed["fields"], "⏱️ Restocked after", duration(state["restocked_after_seconds"]))
        else:
            add_field(embed["fields"], "⏱️ First seen by tracker", state.get("first_seen_at"))
    elif product.get("availability") == "sold_out_or_notify":
        if state.get("listed_for_seconds") is not None:
            add_field(embed["fields"], "⏱️ Listed for", duration(state["listed_for_seconds"]))
        unavailable_since = state.get("unavailable_since") or state.get("status_changed_at")
        age = elapsed_seconds(unavailable_since, checked_at)
        if product.get("missing_from_outlet"):
            status_text = "Recently removed • may return shortly" if age is None or age < UNAVAILABLE_GRACE_SECONDS else "No longer listed on the ASUS outlet page"
        else:
            status_text = "Notify Me / unavailable" if age is None or age < UNAVAILABLE_GRACE_SECONDS else "Temporarily unavailable"
        since = parse_time(unavailable_since)
        since_text = since.astimezone().strftime("%d %b %I:%M %p") if since else "Unknown"
        add_field(embed["fields"], "⏱️ Availability", f"{status_text}\nSince {since_text}")
    else:
        add_field(embed["fields"], "⏱️ Availability", "ASUS did not expose a clear Buy or Notify Me state during this check.")

    url_check = product.get("url_check") if isinstance(product.get("url_check"), dict) else {}
    url_status = url_check.get("status")
    if url_status == "ghost_suspected":
        code = url_check.get("http_status") or 404
        add_field(
            embed["fields"],
            "🔎 Outlet Page Check",
            f"HTTP {code} on two consecutive checks. The product page may be stale; stock status is unchanged.",
        )
    elif url_status == "not_found_once":
        code = url_check.get("http_status") or 404
        add_field(
            embed["fields"],
            "🔎 Outlet Page Check",
            f"HTTP {code} once. Waiting for another check; no availability change has been made.",
        )

    last_price = state.get("last_price_event")
    if isinstance(last_price, dict):
        when = parse_time(last_price.get("checked_at"))
        age = elapsed_seconds(last_price.get("checked_at"), checked_at)
        if age is not None and age < 7 * 86400:
            label = "Price dropped" if last_price.get("type") == "price_drop" else "Price increased"
            add_field(
                embed["fields"],
                "Latest Price Update",
                f"{label}: {money(last_price.get('old_price_inr'))} → {money(last_price.get('new_price_inr'))}",
            )

    links = []
    if url:
        links.append(f"[Direct ASUS Store Link]({url})")
    links.append(f"[ASUS Outlet Page]({OUTLET_URL})")
    add_field(embed["fields"], "🔗 Links", " • ".join(links))

    image_url = safe_asus_url(product.get("image_url"))
    if image_url:
        embed["thumbnail"] = {"url": image_url}
    return embed


def make_embed(event: dict) -> dict:
    """Legacy event embed retained for test/compatibility helpers."""
    kind = event.get("type", "unknown")
    product = event.get("product") or {}
    name = str(product.get("name") or "ASUS refurbished product")[:256]
    url = safe_asus_url(product.get("url"))
    details = []
    if kind in {"price_drop", "price_hike"}:
        details.extend([
            f"Previous: {money(event.get('old_price_inr'))}",
            f"Current: {money(event.get('new_price_inr'))}",
            f"Difference: {money(event.get('difference_inr'))}",
        ])
    else:
        details.append(f"Price: {money(product.get('price_inr'))}")
    if product.get("part_number"):
        details.append(f"Product code: {str(product['part_number'])[:80]}")
    embed = {
        "title": EVENT_LABELS.get(kind, "ASUS outlet update"),
        "description": f"**{name}**\n" + "\n".join(details),
        "color": 0x5865F2,
    }
    if url:
        embed["url"] = url
    return embed


def build_payload(events: list[dict], category: str, role_id: str | None = None) -> dict:
    payload = {"embeds": [make_embed(event) for event in events[:10]], "allowed_mentions": {"parse": [], "roles": []}}
    if role_id:
        payload["content"] = f"<@&{role_id}>"
        payload["allowed_mentions"]["roles"] = [role_id]
    return payload


def read_json(path: Path, default):
    if not path.exists():
        return default
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value
    except (OSError, json.JSONDecodeError):
        return default


def write_store(data: dict) -> None:
    MESSAGES_FILE.parent.mkdir(exist_ok=True)
    MESSAGES_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def request_with_retry(method, url: str, **kwargs):
    for attempt in range(2):
        response = method(url, timeout=20, **kwargs)
        if response.status_code != 429:
            return response
        try:
            retry_after = float(response.json().get("retry_after", 2))
        except (ValueError, TypeError):
            retry_after = 2
        if attempt == 0:
            time.sleep(min(max(retry_after, 1), 10))
    response.raise_for_status()
    return response


def make_rich_event_embed(
    event: dict,
    product: dict,
    store: dict,
    price_history: dict,
) -> dict:
    """Build a TrackFurb-style product-detail card for each event alert."""
    key = event_product_key(event)
    record = (store.get("products") or {}).get(key, {})
    previous_state = record.get("state", {}) if isinstance(record, dict) else {}
    checked_at = event.get("checked_at") or datetime.now(timezone.utc).isoformat()
    state = apply_events_to_state(previous_state, product, [event], checked_at)
    embed = make_product_embed(product, state, checked_at, price_history)

    kind = event.get("type", "unknown")
    titles = {
        "new_listing": "🆕 Product Added",
        "restock": "🟢 Product Back in Stock",
        "listing_reappeared": "🔄 Listing Back on Outlet",
        "price_drop": "📉 Price Drop",
        "price_hike": "📈 Price Increase",
        "listing_removed": "⚪ Listing Removed",
        "became_unavailable_or_notify": "⚠️ Now Unavailable",
    }
    colors = {
        "new_listing": 0x2ECC71,
        "restock": 0x2ECC71,
        "listing_reappeared": 0x2ECC71,
        "price_drop": 0x2ECC71,
        "price_hike": 0xE74C3C,
        "listing_removed": 0x95A5A6,
        "became_unavailable_or_notify": 0xE74C3C,
    }
    if kind in titles:
        embed["title"] = titles[kind]
        embed["color"] = colors[kind]
    return embed


def send_notice(
    webhook: str,
    content: str,
    role_id: str | None = None,
    embed: dict | None = None,
) -> None:
    allowed = {"parse": [], "roles": [role_id] if role_id else []}
    payload = {"allowed_mentions": allowed}
    if content:
        payload["content"] = content[:2000]
    if embed:
        payload["embeds"] = [embed]
    response = request_with_retry(
        requests.post,
        webhook,
        params={"wait": "true"},
        json=payload,
    )
    response.raise_for_status()
    time.sleep(REQUEST_PAUSE_SECONDS)


def event_delivery_key(event: dict) -> str:
    """Stable identity for one detected event, independent of webhook credentials."""
    encoded = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def send_events(events: list[dict], environ=None, store: dict | None = None) -> int:
    """Deliver events through a persistent outbox, tracking success per destination.

    Discord webhooks do not provide an idempotency key, so a process crash after
    Discord accepts a message but before the local save can still cause one retry.
    """
    env = environ if environ is not None else os.environ
    if store is None:
        store = read_json(MESSAGES_FILE, {"products": {}})
    if not isinstance(store, dict):
        store = {"products": {}}
    outbox = store.setdefault("event_outbox", {})
    if not isinstance(outbox, dict):
        outbox = {}
        store["event_outbox"] = outbox

    now = datetime.now(timezone.utc).isoformat()
    for event in events:
        key = event_delivery_key(event)
        outbox.setdefault(key, {
            "event": event,
            "delivered_targets": [],
            "created_at": event.get("checked_at") or now,
        })
    # Save queued events before attempting network delivery.
    write_store(store)

    # Event snapshots are written by scraper.py before product_details.py enriches
    # latest.json. Merge the enriched current product into both fresh and retried
    # outbox events so every destination receives the verified specs and image.
    latest_snapshot = read_json(LATEST_FILE, {})
    latest_products = latest_snapshot.get("products", []) if isinstance(latest_snapshot, dict) else []
    latest_by_key = {
        str(product.get("part_number") or product.get("url") or product.get("name") or ""): product
        for product in latest_products
        if isinstance(product, dict)
    }
    price_history = read_json(PRICE_HISTORY_FILE, {"products": {}})
    if not isinstance(price_history, dict) or not isinstance(price_history.get("products"), dict):
        price_history = {"products": {}}

    sent = 0
    for key, item in list(outbox.items()):
        event = item.get("event") or {}
        event_product = event.get("product") or {}
        current_product = latest_by_key.get(event_product_key(event))
        if current_product:
            product = {**event_product, **current_product}
            event["product"] = product
            item["event"] = event
        else:
            product = event_product

        category = str(product.get("category") or "other").lower()
        category = category if category in CATEGORIES else "other"
        embed = make_rich_event_embed(event, product, store, price_history)

        targets = [
            (f"category:{category}", webhook_for(category, env), role_for(category, env)),
            (f"event:{EVENT_CHANNELS.get(event.get('type', 'unknown'), '')}", event_webhook_for(event.get("type", "unknown"), env), event_role_for(event.get("type", "unknown"), env)),
        ]
        seen_webhooks = set()
        delivered = set(item.get("delivered_targets", []))
        for target_key, webhook, role_id in targets:
            if not webhook or webhook in seen_webhooks:
                continue
            seen_webhooks.add(webhook)
            if target_key in delivered:
                continue
            mention = f"<@&{role_id}>" if role_id else ""
            send_notice(webhook, mention, role_id, embed=embed)
            delivered.add(target_key)
            item["delivered_targets"] = sorted(delivered)
            write_store(store)
            sent += 1

        # Keep unfinished events for the next scheduled run; completed events
        # remain briefly for dedupe, then are pruned to bound the state file.
        expected = [target for target, hook, _ in targets if hook]
        expected_unique = []
        seen = set()
        for target, hook, _ in targets:
            if hook and hook not in seen:
                expected_unique.append(target)
                seen.add(hook)
        if expected_unique and all(target in delivered for target in expected_unique):
            item["completed_at"] = now

    cutoff = datetime.now(timezone.utc).timestamp() - 30 * 86400
    for key, item in list(outbox.items()):
        completed = parse_time(item.get("completed_at"))
        if completed and completed.timestamp() < cutoff:
            del outbox[key]
    write_store(store)
    return sent


def card_targets(product: dict, environ=None) -> list[tuple[str, str]]:
    """Persistent product cards live only in category channels.

    #new-listings-restocks is an event feed, not a catalogue mirror. New-listing
    and restock notices are sent there by send_events().
    """
    env = environ if environ is not None else os.environ
    category = str(product.get("category") or "other").lower()
    category = category if category in CATEGORIES else "other"
    category_hook = webhook_for(category, env)
    return [(f"category_{category}", category_hook)] if category_hook else []


def create_card(
    webhook: str,
    embed: dict,
    content: str | None = None,
    role_id: str | None = None,
) -> str:
    payload = {
        "embeds": [embed],
        "allowed_mentions": {"parse": [], "roles": [role_id] if role_id else []},
    }
    if content:
        payload["content"] = content[:2000]
    response = request_with_retry(
        requests.post,
        webhook,
        params={"wait": "true"},
        json=payload,
    )
    response.raise_for_status()
    message_id = response.json().get("id")
    if not message_id:
        raise RuntimeError("Discord did not return a message ID for the product card.")
    time.sleep(REQUEST_PAUSE_SECONDS)
    return str(message_id)


def edit_card(webhook: str, message_id: str, embed: dict) -> bool:
    edit_url = f"{webhook}/messages/{message_id}"
    response = request_with_retry(
        requests.patch,
        edit_url,
        json={"embeds": [embed], "allowed_mentions": {"parse": []}},
    )
    if response.status_code == 404:
        return False
    response.raise_for_status()
    time.sleep(REQUEST_PAUSE_SECONDS)
    return True


def delete_card(webhook: str, message_id: str) -> bool:
    """Delete one message previously created by this webhook; 404 means already gone."""
    response = request_with_retry(
        requests.delete,
        f"{webhook}/messages/{message_id}",
    )
    if response.status_code == 404:
        return True
    response.raise_for_status()
    time.sleep(REQUEST_PAUSE_SECONDS)
    return True


def cleanup_legacy_master_feed_posts(environ=None) -> tuple[int, int]:
    """Remove catalogue cards, offer cards and leaderboard from the event-only feed."""
    env = environ if environ is not None else os.environ
    master_webhook = event_webhook_for("new_listing", env)
    if not master_webhook:
        print("Legacy master-feed cleanup skipped: no new-listings webhook configured.")
        return 0, 0

    store = read_json(MESSAGES_FILE, {"products": {}})
    if not isinstance(store, dict):
        store = {"products": {}}
    deleted = 0
    pending = 0

    products = store.get("products", {})
    if isinstance(products, dict):
        for record in products.values():
            if not isinstance(record, dict):
                continue
            messages = record.get("messages", {})
            if not isinstance(messages, dict):
                continue
            old_card = messages.get("master_listings")
            if not isinstance(old_card, dict) or not old_card.get("message_id"):
                continue
            try:
                delete_card(master_webhook, str(old_card["message_id"]))
                messages.pop("master_listings", None)
                deleted += 1
            except Exception as exc:
                pending += 1
                print(f"Could not remove one legacy master product card: {exc}", file=sys.stderr)

    # Old offer records had no destination marker and were created through the
    # master-channel fallback. New dedicated-channel records are marked explicitly.
    old_offers = store.get("offers", {})
    if isinstance(old_offers, dict):
        for offer_id, record in list(old_offers.items()):
            if not isinstance(record, dict) or record.get("destination") == "offers":
                continue
            message_id = record.get("message_id")
            if not message_id:
                old_offers.pop(offer_id, None)
                continue
            try:
                delete_card(master_webhook, str(message_id))
                old_offers.pop(offer_id, None)
                deleted += 1
            except Exception as exc:
                pending += 1
                print(f"Could not remove one legacy offer card: {exc}", file=sys.stderr)

    leaderboard = store.get("price_leaderboard")
    if isinstance(leaderboard, dict) and leaderboard.get("message_id"):
        try:
            delete_card(master_webhook, str(leaderboard["message_id"]))
            store.pop("price_leaderboard", None)
            deleted += 1
        except Exception as exc:
            pending += 1
            print(f"Could not remove the legacy price leaderboard: {exc}", file=sys.stderr)

    write_store(store)
    print(f"Legacy master-feed posts removed: {deleted}; pending cleanup: {pending}.")
    return deleted, pending


def build_price_leaderboard_embed(products: list[dict], price_history: dict, checked_at: str, limit: int = 10) -> dict:
    """Build a catalogue snapshot from currently available listings and tracked lows."""
    archive = price_history.get('products', {}) if isinstance(price_history, dict) else {}
    available = []
    record_lows = []
    for product in products:
        price = product.get('price_inr')
        if product.get('missing_from_outlet') or product.get('availability') != 'available':
            continue
        if not isinstance(price, (int, float)) or price <= 0:
            continue
        key = str(product.get('part_number') or product.get('url') or product.get('name') or '')
        record = archive.get(key, {}) if isinstance(archive, dict) else {}
        lowest = record.get('lowest_price_inr') if isinstance(record, dict) else None
        item = {'product': product, 'price': price, 'lowest': lowest}
        available.append(item)
        if isinstance(lowest, (int, float)) and price <= lowest:
            record_lows.append(item)
    available.sort(key=lambda item: (item['price'], str(item['product'].get('name') or '').lower()))
    record_lows.sort(key=lambda item: (item['price'], str(item['product'].get('name') or '').lower()))
    def line(item):
        product = item['product']
        name = str(product.get('name') or 'ASUS refurbished laptop')[:100]
        url = safe_asus_url(product.get('url'))
        label = f"[{name}]({url})" if url else name
        category = str(product.get('category') or 'other').upper()
        return f"**{money(item['price'])}** · {category} · {label}"
    cheapest_lines = [f"**{index}.** {line(item)}" for index, item in enumerate(available[:limit], 1)]
    low_lines = [f"• {line(item)}" for item in record_lows[:5]]
    if not cheapest_lines:
        cheapest_lines = ['No currently available products with a confirmed price.']
    if not low_lines:
        low_lines = ['No products have reached a recorded low yet.']
    def split_field_values(lines: list[str], max_length: int = 950) -> list[str]:
        chunks = []
        current = []
        current_length = 0
        for entry in lines:
            extra = len(entry) + (1 if current else 0)
            if current and current_length + extra > max_length:
                chunks.append("\n".join(current))
                current = []
                current_length = 0
            current.append(entry)
            current_length += len(entry) + (1 if len(current) > 1 else 0)
        if current:
            chunks.append("\n".join(current))
        return chunks or ["No entries."]

    cheapest_chunks = split_field_values(cheapest_lines)
    low_chunks = split_field_values(low_lines)
    fields = []
    for index, value in enumerate(cheapest_chunks, 1):
        suffix = f" ({index}/{len(cheapest_chunks)})" if len(cheapest_chunks) > 1 else ""
        fields.append({
            "name": f"💸 Cheapest available{suffix} ({min(limit, len(available))}/{len(available)})",
            "value": value,
            "inline": False,
        })
    for index, value in enumerate(low_chunks, 1):
        suffix = f" ({index}/{len(low_chunks)})" if len(low_chunks) > 1 else ""
        fields.append({
            "name": f"🏆 At or below recorded low{suffix} ({len(record_lows)})",
            "value": value,
            "inline": False,
        })

    return {
        "title": "🏷️ ASUS Refurbished Price Leaderboard",
        "description": "Cheapest currently available listings on the ASUS India refurbished outlet. Prices and records are based on tracker observations only.",
        "color": 0x3498DB,
        "fields": fields,
        "footer": {"text": f"ASUS India • Refurbished Outlet Tracker • {len(available)} priced available products"},
        "timestamp": checked_at,
    }


def build_price_leaderboard_data(
    products: list[dict],
    price_history: dict,
    checked_at: str,
    limit: int = 10,
    product_details: dict | None = None,
) -> dict:
    """Create separate live-available and historical/unavailable catalogue feeds."""
    archive = price_history.get("products", {}) if isinstance(price_history, dict) else {}
    details_cache = product_details if isinstance(product_details, dict) else {}
    entries = []
    archive_entries = []

    def history_values(record: dict) -> tuple[list[float], list[dict]]:
        observations = record.get("observations", [])
        if not isinstance(observations, list):
            return [], []
        valid = [
            item for item in observations
            if isinstance(item, dict) and isinstance(item.get("price_inr"), (int, float))
        ]
        trend = [item["price_inr"] for item in valid[-12:]]
        points = [
            {"checked_at": item.get("checked_at"), "price_inr": item["price_inr"]}
            for item in valid[-90:] if isinstance(item.get("checked_at"), str)
        ]
        return trend, points

    for product in products:
        key = str(product.get("part_number") or product.get("url") or product.get("name") or "")
        record = archive.get(key, {}) if isinstance(archive, dict) else {}
        if not isinstance(record, dict):
            record = {}
        observations = record.get("observations", [])
        if not isinstance(observations, list):
            observations = []
        history_trend, history_points = history_values(record)
        lowest = record.get("lowest_price_inr")
        highest = record.get("highest_price_inr")
        original = product.get("original_price_inr")
        price = product.get("price_inr")
        valid_price = isinstance(price, (int, float)) and price > 0
        detail = details_cache.get(str(product.get("part_number") or ""), {})
        if not isinstance(detail, dict):
            detail = {}
        specs = detail.get("specs", {})
        if not isinstance(specs, dict):
            specs = {}
        description = detail.get("description") if isinstance(detail.get("description"), str) else product.get("description")
        condition = detail.get("condition") if isinstance(detail.get("condition"), str) else "ASUS refurbished"

        if not product.get("missing_from_outlet") and product.get("availability") == "available" and valid_price:
            trend = history_trend[-11:]
            if not trend or trend[-1] != price:
                trend.append(price)
            entries.append({
                "part_number": product.get("part_number"),
                "name": product.get("name"),
                "category": product.get("category") or "other",
                "price_inr": price,
                "original_price_inr": original if isinstance(original, (int, float)) else None,
                "savings_inr": round(original - price, 2) if isinstance(original, (int, float)) and original > price else None,
                "recorded_low_inr": lowest if isinstance(lowest, (int, float)) else None,
                "above_recorded_low_inr": round(price - lowest, 2) if isinstance(lowest, (int, float)) else None,
                "at_recorded_low": isinstance(lowest, (int, float)) and price <= lowest,
                "observations": len(observations),
                "price_trend": trend[-12:],
                "price_history_points": history_points,
                "highest_recorded_price_inr": highest if isinstance(highest, (int, float)) else None,
                "url": safe_asus_url(product.get("url")),
                "url_check": product.get("url_check") if isinstance(product.get("url_check"), dict) else None,
                "image_url": product.get("image_url"),
                "specs": specs,
                "description": description,
                "condition": condition,
            })
            continue

        # Do not infer that a missing listing is sold out. Absence from the
        # catalogue is its own state, separate from an explicit Notify Me state.
        missing = bool(product.get("missing_from_outlet"))
        availability = product.get("availability", "unknown")
        if missing:
            if int(product.get("missing_checks", 0) or 0) >= 2:
                archive_status = "not_listed"
                status_label = "Not listed · confirmed absent"
            else:
                archive_status = "recently_removed"
                status_label = "Recently removed · awaiting confirmation"
        elif availability == "sold_out_or_notify":
            archive_status = "notify_me"
            status_label = "Notify Me / unavailable"
        elif availability == "available":
            archive_status = "available_unpriced"
            status_label = "Available · price not captured"
        else:
            archive_status = "availability_unconfirmed"
            status_label = "Availability unconfirmed"

        last_price = price if valid_price else None
        if last_price is None and observations:
            last_observation = next(
                (item for item in reversed(observations)
                 if isinstance(item, dict) and isinstance(item.get("price_inr"), (int, float))),
                None,
            )
            if last_observation:
                last_price = last_observation["price_inr"]
        if last_price is None and isinstance(lowest, (int, float)):
            last_price = lowest

        last_observation_at = next(
            (item.get("checked_at") for item in reversed(observations)
             if isinstance(item, dict) and isinstance(item.get("checked_at"), str)),
            None,
        )
        last_seen_at = (
            product.get("last_seen_at")
            or last_observation_at
            or product.get("missing_since")
            or checked_at
        )
        missing_checks = int(product.get("missing_checks", 0) or 0)
        archive_entries.append({
            "part_number": product.get("part_number"),
            "name": product.get("name"),
            "category": product.get("category") or "other",
            "archive_status": archive_status,
            "status_label": status_label,
            "availability": availability,
            "missing_from_outlet": missing,
            "missing_checks": missing_checks,
            "missing_since": product.get("missing_since"),
            "last_seen_at": last_seen_at,
            "price_inr": last_price,
            "last_seen_price_inr": last_price,
            "original_price_inr": original if isinstance(original, (int, float)) else None,
            "recorded_low_inr": lowest if isinstance(lowest, (int, float)) else None,
            "highest_recorded_price_inr": highest if isinstance(highest, (int, float)) else None,
            "observations": len(observations),
            "price_trend": history_trend,
            "price_history_points": history_points,
            "url": safe_asus_url(product.get("url")),
            "url_check": product.get("url_check") if isinstance(product.get("url_check"), dict) else None,
            "image_url": product.get("image_url"),
            "specs": specs,
            "description": description,
            "condition": condition,
        })

    entries.sort(key=lambda item: (item["price_inr"], str(item.get("name") or "").lower()))
    lows = [item for item in entries if item["at_recorded_low"]]
    archive_entries.sort(
        key=lambda item: (
            item.get("last_seen_at") or "",
            str(item.get("name") or "").lower(),
        ),
        reverse=True,
    )
    status_counts: dict[str, int] = {}
    for item in archive_entries:
        status_counts[item["archive_status"]] = status_counts.get(item["archive_status"], 0) + 1

    return {
        "generated_at": checked_at,
        "source": OUTLET_URL,
        "currency": "INR",
        "available_priced_count": len(entries),
        "products": entries,
        "cheapest_available": entries[:limit],
        "at_or_below_recorded_low": lows[:limit],
        "at_or_below_recorded_low_count": len(lows),
        "archive_count": len(archive_entries),
        "archive_status_counts": status_counts,
        "archive_products": archive_entries,
        "note": "Recorded lows reflect this tracker archive only, not ASUS full historical pricing. Archive prices are last-observed prices, not current offers.",
    }


def sync_price_leaderboard(products: list[dict], price_history: dict, checked_at: str, environ=None, store: dict | None = None) -> tuple[int, int]:
    env = environ if environ is not None else os.environ
    webhook = event_webhook_for('new_listing', env)
    if not webhook:
        print('Price leaderboard skipped: no master listings webhook configured.')
        return 0, 0
    if store is None:
        store = read_json(MESSAGES_FILE, {'products': {}})
    if not isinstance(store, dict):
        store = {'products': {}}
    embed = build_price_leaderboard_embed(products, price_history, checked_at)
    digest = hashlib.sha256(json.dumps(embed, sort_keys=True).encode('utf-8')).hexdigest()
    existing = store.get('price_leaderboard', {})
    message_id = existing.get('message_id') if isinstance(existing, dict) else None
    if message_id and existing.get('embed_hash') == digest:
        return 0, 0
    if message_id and edit_card(webhook, str(message_id), embed):
        store['price_leaderboard'] = {'message_id': str(message_id), 'embed_hash': digest}
        write_store(store)
        return 0, 1
    new_id = create_card(webhook, embed)
    store['price_leaderboard'] = {'message_id': new_id, 'embed_hash': digest}
    write_store(store)
    return 1, 0

def sync_product_cards(
    products: list[dict],
    events: list[dict],
    checked_at: str,
    environ=None,
    price_history: dict | None = None,
) -> tuple[int, int]:
    env = environ if environ is not None else os.environ
    store = read_json(MESSAGES_FILE, {"products": {}})
    if not isinstance(store, dict):
        store = {"products": {}}
    if not isinstance(store.get("products"), dict):
        store["products"] = {}

    events_by_key: dict[str, list[dict]] = defaultdict(list)
    for event in events:
        key = event_product_key(event)
        if key:
            events_by_key[key].append(event)

    created = 0
    edited = 0
    for product in products:
        key = str(product.get("part_number") or product.get("url") or product.get("name") or "")
        if not key:
            continue
        record = store["products"].setdefault(key, {"messages": {}, "state": {}})
        record["state"] = apply_events_to_state(
            record.get("state", {}),
            product,
            events_by_key.get(key, []),
            checked_at,
        )
        embed = make_product_embed(
            product,
            record["state"],
            checked_at,
            price_history=price_history,
        )
        embed_hash = hashlib.sha256(json.dumps(embed, sort_keys=True).encode("utf-8")).hexdigest()

        messages = record.setdefault("messages", {})
        for target_key, webhook in card_targets(product, env):
            existing = messages.get(target_key) or {}
            old_id = existing.get("message_id")
            if old_id and existing.get("embed_hash") == embed_hash:
                continue
            if old_id and edit_card(webhook, str(old_id), embed):
                messages[target_key] = {"message_id": str(old_id), "embed_hash": embed_hash}
                edited += 1
            else:
                new_id = create_card(webhook, embed)
                messages[target_key] = {"message_id": new_id, "embed_hash": embed_hash}
                created += 1
            write_store(store)

        # Persist state even when no webhook is configured yet.
        write_store(store)

    print(f"Persistent product cards created: {created}")
    print(f"Persistent product cards edited: {edited}")
    return created, edited





def send_watch_events(events: list[dict], latest_products: list[dict], environ=None) -> int:
    """Send tracked events to the authenticated Worker for per-user DM matching."""
    env = environ if environ is not None else os.environ
    endpoint = env.get("WATCH_EVENTS_URL", "").strip()
    token = env.get("WATCH_EVENTS_TOKEN", "").strip()
    if not endpoint and not token:
        return 0
    if not endpoint or not token:
        print("Personal watch alerts are not configured completely; skipping.")
        return 0
    if not events:
        return 0

    latest_by_key = {
        str(product.get("part_number") or product.get("url") or product.get("name") or ""): product
        for product in latest_products if isinstance(product, dict)
    }
    prepared = []
    for event in events:
        if not isinstance(event, dict):
            continue
        event_product = event.get("product") if isinstance(event.get("product"), dict) else {}
        key = str(event.get("product_key") or event_product.get("part_number") or "")
        product = {**event_product, **latest_by_key.get(key, {})}
        prepared.append({
            "type": event.get("type"),
            "product_key": key,
            "checked_at": event.get("checked_at"),
            "old_price_inr": event.get("old_price_inr"),
            "new_price_inr": event.get("new_price_inr"),
            "product": {
                "name": product.get("name"),
                "part_number": product.get("part_number"),
                "category": product.get("category"),
                "price_inr": product.get("price_inr"),
                "url": safe_asus_url(product.get("url")),
                "specs": product.get("specs") if isinstance(product.get("specs"), dict) else {},
            },
        })
    if not prepared:
        return 0

    total_sent = 0
    for start in range(0, len(prepared), 50):
        batch = prepared[start:start + 50]
        for attempt in range(5):
            try:
                response = requests.post(
                    endpoint,
                    headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
                    json={"events": batch},
                    timeout=30,
                )
                response.raise_for_status()
                result = response.json()
            except requests.RequestException:
                if attempt == 4:
                    raise
                time.sleep(min(2 ** attempt, 8))
                continue
            total_sent += int(result.get("sent", 0) or 0)
            if result.get("complete", True):
                break
            if attempt == 4:
                raise RuntimeError("Personal watch DM batch did not finish after five requests.")
            time.sleep(1)
    return total_sent




def build_notification_status(
    checked_at: str,
    event_deliveries: int,
    event_error: bool,
    event_destinations_configured: int,
    watchlists_configured: bool,
    watch_dm_deliveries: int,
    watch_error: bool,
    cards_created: int,
    cards_edited: int,
) -> dict:
    """Build a public-safe summary; never include webhook URLs, tokens or user IDs."""
    return {
        "generated_at": checked_at,
        "public_events": {
            "status": "failed" if event_error else "success",
            "deliveries": int(event_deliveries),
            "destinations_configured": int(event_destinations_configured),
        },
        "personal_watchlists": {
            "status": (
                "failed" if watch_error else
                "success" if watchlists_configured else
                "not_configured"
            ),
            "configured": bool(watchlists_configured),
            "dm_deliveries": int(watch_dm_deliveries),
        },
        "product_cards": {
            "status": "success",
            "created": int(cards_created),
            "edited": int(cards_edited),
        },
    }


def save_notification_status(status: dict) -> None:
    NOTIFICATION_STATUS_FILE.parent.mkdir(exist_ok=True)
    NOTIFICATION_STATUS_FILE.write_text(
        json.dumps(status, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def main() -> None:
    latest = read_json(LATEST_FILE, None)
    if not isinstance(latest, dict) or not isinstance(latest.get("products"), list):
        print("No valid data/latest.json found; product cards were not synced.", file=sys.stderr)
        sys.exit(1)

    event_data = read_json(EVENTS_FILE, {})
    events = event_data.get("events", []) if isinstance(event_data, dict) else []
    if event_data.get("baseline_created"):
        events = []
        print("Initial baseline; event pings suppressed.")

    checked_at = latest.get("checked_at") or datetime.now(timezone.utc).isoformat()
    log_discord_configuration()
    cleanup_legacy_master_feed_posts()
    delivery_error = None
    try:
        sent = send_events(events)
    except Exception as exc:
        # The outbox records successful destinations before propagating failure.
        # Still sync editable cards so the product state is not held back.
        sent = 0
        delivery_error = exc
        print(f"Discord event delivery incomplete; pending events saved for retry: {exc}", file=sys.stderr)

    watch_configured = bool(
        os.environ.get("WATCH_EVENTS_URL", "").strip()
        and os.environ.get("WATCH_EVENTS_TOKEN", "").strip()
    )
    watch_sent = 0
    watch_error = False
    try:
        watch_sent = send_watch_events(events, latest["products"])
        if watch_sent:
            print(f"Personal watchlist DM deliveries: {watch_sent}")
    except Exception as exc:
        watch_error = True
        print(f"Personal watchlist delivery incomplete: {exc}", file=sys.stderr)

    price_history = read_json(PRICE_HISTORY_FILE, {"products": {}})
    product_details = read_json(PRODUCT_DETAILS_FILE, {})
    leaderboard_data = build_price_leaderboard_data(
        latest['products'], price_history, checked_at, product_details=product_details
    )
    if isinstance(product_details, dict):
        for item in leaderboard_data['products']:
            detail = product_details.get(str(item.get('part_number') or ''), {})
            if isinstance(detail, dict):
                specs = detail.get('specs', {})
                item['specs'] = specs if isinstance(specs, dict) else {}
                item['description'] = detail.get('description') if isinstance(detail.get('description'), str) else None
                item['condition'] = detail.get('condition') if isinstance(detail.get('condition'), str) else None
    Path('data').mkdir(exist_ok=True)
    Path('data/price_leaderboard.json').write_text(json.dumps(leaderboard_data, indent=2, ensure_ascii=False), encoding='utf-8')
    if not isinstance(price_history, dict) or not isinstance(price_history.get("products"), dict):
        price_history = {"products": {}}
    created, edited = sync_product_cards(
        latest["products"],
        events,
        checked_at,
        price_history=price_history,
    )
    configured_destinations = sum(
        item.get("webhook") == "valid"
        for item in discord_configuration_status()
    )
    notification_status = build_notification_status(
        checked_at=datetime.now(timezone.utc).isoformat(),
        event_deliveries=sent,
        event_error=delivery_error is not None,
        event_destinations_configured=configured_destinations,
        watchlists_configured=watch_configured,
        watch_dm_deliveries=watch_sent,
        watch_error=watch_error,
        cards_created=created,
        cards_edited=edited,
    )
    save_notification_status(notification_status)
    print(f"Event notification deliveries: {sent}")
    print(f"Category product cards synced: {created} created, {edited} edited.")
    print("New-listing/restock feed contains event notices only.")
    if delivery_error:
        raise delivery_error


if __name__ == "__main__":
    main()
