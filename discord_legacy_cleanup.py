#!/usr/bin/env python3
"""Run the one-time, resumable migration that removes old ASUS event embeds."""

from __future__ import annotations

import json
import os
import sys
from urllib.parse import urlsplit, urlunsplit

import requests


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


def run_cleanup(environ: dict[str, str] | None = None) -> dict:
    env = environ if environ is not None else os.environ
    endpoint_value = env.get("WATCH_EVENTS_URL", "").strip()
    token = env.get("WATCH_EVENTS_TOKEN", "").strip()
    if not endpoint_value or not token:
        raise ValueError("WATCH_EVENTS_URL and WATCH_EVENTS_TOKEN are required for automatic cleanup.")

    endpoint = cleanup_endpoint(endpoint_value)
    webhooks = webhook_payload(env)
    response = requests.post(
        endpoint,
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        },
        json={"webhooks": webhooks},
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


def main() -> None:
    try:
        result = run_cleanup()
    except Exception as exc:
        print("Legacy Discord message cleanup is pending: " + str(exc), file=sys.stderr)
        raise SystemExit(1)

    print(
        "Legacy Discord cleanup progress: "
        f"{int(result.get('deleted', 0) or 0)} deleted in this run; "
        f"{int(result.get('total_deleted', 0) or 0)} deleted overall; "
        f"{int(result.get('total_scanned', 0) or 0)} messages scanned overall."
    )
    if result.get("complete"):
        print("Legacy Discord event cleanup is complete; future runs will skip the migration.")
    elif result.get("already_complete"):
        print("Legacy Discord event cleanup was already completed; no messages were changed.")
    else:
        print("Legacy Discord cleanup will resume automatically on the next tracker run.")


if __name__ == "__main__":
    main()
