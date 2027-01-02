#!/usr/bin/env python3
"""Run the one-time, resumable migration that removes old ASUS event embeds."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import requests


MESSAGES_FILE = Path("data/discord_messages.json")
MAX_CLEANUP_REQUESTS = 20
EXPECTED_CLEANUP_FEATURE = "one-time-event-alert-and-duplicate-card-scan-v5"

EVENT_WEBHOOK_ENV = {
    "new_listings_restocks": "DISCORD_WEBHOOK_NEW_LISTINGS_RESTOCKS",
    "price_drops": "DISCORD_WEBHOOK_PRICE_DROPS",
    "price_hikes": "DISCORD_WEBHOOK_PRICE_HIKES",
    "unavailable": "DISCORD_WEBHOOK_UNAVAILABLE",
}
CATEGORY_WEBHOOK_ENV = {
    "vivobook": "DISCORD_WEBHOOK_VIVOBOOK",
    "zenbook": "DISCORD_WEBHOOK_ZENBOOK",
    "tuf": "DISCORD_WEBHOOK_TUF",
    "rog": "DISCORD_WEBHOOK_ROG",
    "aio": "DISCORD_WEBHOOK_AIO",
    "other": "DISCORD_WEBHOOK_OTHER",
}


def cleanup_endpoint(watch_events_url: str) -> str:
    parsed = urlsplit(watch_events_url.strip())
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.query
        or parsed.fragment
        or not parsed.path.rstrip("/").endswith("/watch-events")
    ):
        raise ValueError("WATCH_EVENTS_URL must be the HTTPS Worker /watch-events endpoint.")
    path = parsed.path.rstrip("/")[: -len("/watch-events")] + "/cleanup-legacy-events"
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def verify_worker_version(environ: dict[str, str] | None = None) -> str:
    """Refuse cleanup unless the configured host is running the expected Worker code."""
    env = environ if environ is not None else os.environ
    endpoint_value = env.get("WATCH_EVENTS_URL", "").strip()
    if not endpoint_value:
        raise ValueError("WATCH_EVENTS_URL is required to verify the current Cloudflare Worker.")

    cleanup_endpoint(endpoint_value)
    parsed = urlsplit(endpoint_value)
    health_url = urlunsplit((parsed.scheme, parsed.netloc, "/health", "", ""))
    try:
        response = requests.get(health_url, timeout=20)
    except requests.RequestException as exc:
        raise RuntimeError(
            f"Could not verify the Cloudflare Worker at https://{parsed.netloc}: {exc}"
        ) from exc

    try:
        health = response.json()
    except ValueError as exc:
        raise RuntimeError(
            f"The Worker health endpoint at https://{parsed.netloc}/health did not return JSON."
        ) from exc

    if not response.ok:
        raise RuntimeError(
            f"Worker health check at https://{parsed.netloc}/health returned HTTP {response.status_code}."
        )
    actual = (health.get("features") or {}).get("legacy_card_cleanup")
    if actual != EXPECTED_CLEANUP_FEATURE:
        raise RuntimeError(
            f"Refusing to run cleanup against https://{parsed.netloc}: "
            f"Worker reports legacy_card_cleanup={actual!r}, "
            f"but {EXPECTED_CLEANUP_FEATURE!r} is required. "
            "The cleanup endpoint is stale or points to the wrong Worker."
        )
    print(
        f"Verified current ASUS tracker Worker at https://{parsed.netloc} ({actual}).",
        flush=True,
    )
    return actual


def webhook_payload(environ: dict[str, str]) -> dict[str, str]:
    missing = [
        env_name for env_name in EVENT_WEBHOOK_ENV.values()
        if not environ.get(env_name, "").strip()
    ]
    if missing:
        raise ValueError(
            "Legacy event webhook secrets are missing: "
            + ", ".join(missing)
            + ". Keep the old event webhook secrets until cleanup completes."
        )

    payload = {
        key: environ[env_name].strip()
        for key, env_name in CATEGORY_WEBHOOK_ENV.items()
        if environ.get(env_name, "").strip()
    }
    payload.update({
        key: environ[env_name].strip()
        for key, env_name in EVENT_WEBHOOK_ENV.items()
    })
    shared = environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if shared:
        payload["shared_fallback"] = shared
    return payload


def canonical_product_cards_payload(store: dict) -> dict[str, str]:
    """Return one saved category-card message ID per unambiguous product."""
    products = store.get("products", {}) if isinstance(store, dict) else {}
    if not isinstance(products, dict):
        return {}

    canonical: dict[str, str] = {}
    for part_number, record in products.items():
        if not isinstance(part_number, str) or not part_number.strip():
            continue
        messages = record.get("messages", {}) if isinstance(record, dict) else {}
        if not isinstance(messages, dict):
            continue
        category_cards = [
            value for key, value in messages.items()
            if key.startswith("category_")
            and isinstance(value, dict)
            and str(value.get("message_id", "")).strip().isdigit()
        ]
        # If the index itself has multiple category cards for a SKU, do not guess.
        if len(category_cards) == 1:
            canonical[part_number.strip().upper()] = str(category_cards[0]["message_id"]).strip()
    return canonical


def load_canonical_product_cards() -> dict[str, str]:
    if not MESSAGES_FILE.exists():
        raise ValueError("data/discord_messages.json is missing; cannot identify canonical product cards.")
    try:
        store = json.loads(MESSAGES_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("Could not read the canonical Discord message index: " + str(exc)) from exc
    canonical = canonical_product_cards_payload(store)
    if not canonical:
        raise ValueError("No unambiguous canonical product-card IDs were found; refusing duplicate cleanup.")
    return canonical


def run_cleanup(environ: dict[str, str] | None = None) -> dict:
    env = environ if environ is not None else os.environ
    endpoint_value = env.get("WATCH_EVENTS_URL", "").strip()
    token = env.get("WATCH_EVENTS_TOKEN", "").strip()
    if not endpoint_value or not token:
        raise ValueError("WATCH_EVENTS_URL and WATCH_EVENTS_TOKEN are required for automatic cleanup.")

    endpoint = cleanup_endpoint(endpoint_value)
    webhooks = webhook_payload(env)
    canonical_product_cards = load_canonical_product_cards()
    response = requests.post(
        endpoint,
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        },
        json={
            "webhooks": webhooks,
            "canonical_product_cards": canonical_product_cards,
        },
        timeout=45,
    )
    try:
        result = response.json()
    except ValueError:
        result = {"error": response.text[:300]}
    if not response.ok:
        raise RuntimeError(
            "Cloudflare legacy Discord cleanup returned HTTP "
            + str(response.status_code)
            + ": "
            + str(result.get("error") or "request failed")
        )
    return result



def run_cleanup_until_complete(
    environ: dict[str, str] | None = None,
    *,
    max_requests: int = MAX_CLEANUP_REQUESTS,
    delay_seconds: float = 1.0,
    on_progress=None,
) -> dict:
    """Advance the resumable migration in bounded batches until it finishes."""
    if max_requests < 1:
        raise ValueError("max_requests must be at least 1")

    for request_number in range(1, max_requests + 1):
        result = run_cleanup(environ)
        if on_progress is not None:
            on_progress(result, request_number, max_requests)
        if result.get("complete") or result.get("already_complete"):
            return result
        if request_number < max_requests and delay_seconds > 0:
            time.sleep(delay_seconds)

    raise RuntimeError(
        f"Legacy Discord cleanup is still pending after {max_requests} batches. "
        "Its progress is saved; rerun the One-time Discord cleanup workflow to resume."
    )


def print_progress(result: dict, request_number: int | None = None, max_requests: int | None = None) -> None:
    batch = f"batch {request_number}/{max_requests}: " if request_number is not None else ""
    print(
        "Legacy Discord cleanup "
        + batch
        + f"{int(result.get('deleted', 0) or 0)} tracker messages deleted in this batch; "
        + f"{int(result.get('duplicate_cards_deleted', 0) or 0)} duplicate product cards deleted in this batch; "
        + f"{int(result.get('total_duplicate_cards_deleted', 0) or 0)} duplicate product cards deleted overall; "
        + f"{int(result.get('total_scanned', 0) or 0)} messages scanned overall.",
        flush=True,
    )
    channels = result.get("channels", [])
    if isinstance(channels, list):
        for channel in channels:
            if not isinstance(channel, dict) or not channel.get("legacy_event_channel"):
                continue
            name = str(channel.get("channel_name") or channel.get("channel_id") or "unknown")
            webhook_names = ", ".join(str(value) for value in channel.get("webhook_names", []))
            titles = " | ".join(str(value) for value in channel.get("legacy_event_titles_seen", []))
            channel_id = str(channel.get("channel_id") or "unknown")
            print(
                f"Legacy event channel #{name} (ID {channel_id}): webhooks={webhook_names}; "
                f"scanned={int(channel.get('scanned', 0) or 0)}; "
                f"matching alerts={int(channel.get('legacy_event_messages_matched', 0) or 0)}; "
                f"deleted={int(channel.get('deleted', 0) or 0)}; "
                f"titles seen=[{titles}]",
                flush=True,
            )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the one-time resumable Discord cleanup.")
    parser.add_argument(
        "--until-complete",
        action="store_true",
        help="Keep advancing the saved migration cursor until the one-time cleanup is complete.",
    )
    args = parser.parse_args()

    try:
        verify_worker_version()
        if args.until_complete:
            result = run_cleanup_until_complete(on_progress=print_progress)
        else:
            result = run_cleanup()
            print_progress(result)
    except Exception as exc:
        print("Legacy Discord message cleanup is pending: " + str(exc), file=sys.stderr)
        raise SystemExit(1)

    if result.get("complete") or result.get("already_complete"):
        print("Legacy Discord cleanup is complete; one canonical editable card remains for each indexed product.")
    else:
        print(
            "Legacy Discord cleanup is not finished. Run the One-time Discord cleanup workflow again to resume."
        )


if __name__ == "__main__":
    main()
