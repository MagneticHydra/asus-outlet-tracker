#!/usr/bin/env python3
"""Write a public-safe status snapshot for the ASUS Outlet Radar dashboard."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

DATA_DIR = Path("data")
DOCS_DATA_DIR = Path("docs/data")
STATUS_FILE = DATA_DIR / "system_status.json"
LATEST_FILE = DATA_DIR / "latest.json"
LEADERBOARD_FILE = DATA_DIR / "price_leaderboard.json"
NOTIFICATION_FILE = DATA_DIR / "notification_status.json"


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _workflow_url(env: dict) -> str | None:
    run_id = str(env.get("GITHUB_RUN_ID") or "").strip()
    repository = str(env.get("GITHUB_REPOSITORY") or "").strip()
    server = str(env.get("GITHUB_SERVER_URL") or "https://github.com").rstrip("/")
    if not run_id.isdigit() or not repository or "/" not in repository:
        return None
    if not server.startswith("https://"):
        return None
    return f"{server}/{repository}/actions/runs/{run_id}"


def build_system_status(
    previous: dict,
    latest: dict,
    leaderboard: dict,
    notification: dict,
    environ=None,
    generated_at: str | None = None,
) -> dict:
    env = environ if environ is not None else os.environ
    previous = _as_dict(previous)
    previous_scraper = _as_dict(previous.get("scraper"))
    previous_catalogue = _as_dict(previous.get("catalogue"))
    previous_discord = _as_dict(previous.get("discord"))

    scrape_outcome = str(env.get("SCRAPE_OUTCOME") or "unknown").lower()
    discord_outcome = str(env.get("DISCORD_OUTCOME") or "unknown").lower()
    workflow_outcome = str(env.get("WORKFLOW_OUTCOME") or scrape_outcome).lower()
    scrape_succeeded = (
        scrape_outcome == "success"
        and isinstance(latest, dict)
        and bool(latest.get("checked_at"))
    )

    if scrape_succeeded:
        last_successful_at = latest.get("checked_at")
        parsed_count = latest.get("product_count")
        tracked_count = latest.get("tracked_product_count")
        page_checks = _as_dict(latest.get("url_check_stats"))
        event_count = latest.get("event_count")
        parser_note = latest.get("parser_note")
    else:
        last_successful_at = previous_scraper.get("last_successful_at")
        parsed_count = previous_scraper.get("parsed_product_count")
        tracked_count = previous_scraper.get("tracked_product_count")
        page_checks = _as_dict(previous_scraper.get("product_page_checks"))
        event_count = previous_scraper.get("events_detected")
        parser_note = previous_scraper.get("parser_note")

    scraper = {
        "last_successful_at": last_successful_at,
        "last_run_outcome": scrape_outcome,
        "parsed_product_count": parsed_count,
        "tracked_product_count": tracked_count,
        "events_detected": event_count,
        "product_page_checks": page_checks,
        "parser_note": parser_note,
    }

    if scrape_succeeded and isinstance(leaderboard, dict):
        catalogue = {
            "generated_at": leaderboard.get("generated_at"),
            "available_priced_count": leaderboard.get("available_priced_count"),
            "archive_count": leaderboard.get("archive_count"),
            "archive_status_counts": _as_dict(leaderboard.get("archive_status_counts")),
        }
    else:
        catalogue = previous_catalogue

    discord = dict(previous_discord)
    discord["last_run_outcome"] = discord_outcome
    if discord_outcome == "success" and isinstance(notification, dict) and notification:
        discord["last_attempt_at"] = notification.get("generated_at")
        discord["summary"] = notification

    run_number = str(env.get("GITHUB_RUN_NUMBER") or "").strip()
    run_id = str(env.get("GITHUB_RUN_ID") or "").strip()
    workflow = {
        "run_id": run_id or None,
        "run_number": run_number or None,
        "run_url": _workflow_url(env),
        "outcome": workflow_outcome,
        "scrape_outcome": scrape_outcome,
        "discord_outcome": discord_outcome,
    }

    return {
        "schema_version": 1,
        "generated_at": generated_at or datetime.now(timezone.utc).isoformat(),
        "workflow": workflow,
        "scraper": scraper,
        "catalogue": catalogue,
        "discord": discord,
        "note": "Status includes the last successful scrape. A failed run does not erase the previous valid catalogue snapshot.",
    }


def write_system_status(status: dict) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    DOCS_DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(status, indent=2, ensure_ascii=False)
    STATUS_FILE.write_text(payload, encoding="utf-8")
    (DOCS_DATA_DIR / "system_status.json").write_text(payload, encoding="utf-8")


def main() -> None:
    previous = read_json(STATUS_FILE, {})
    latest = read_json(LATEST_FILE, {})
    leaderboard = read_json(LEADERBOARD_FILE, {})
    notification = read_json(NOTIFICATION_FILE, {})
    status = build_system_status(previous, latest, leaderboard, notification)
    write_system_status(status)
    print(
        "System status saved: "
        f"scrape={status['scraper']['last_run_outcome']}; "
        f"workflow={status['workflow']['outcome']}."
    )


if __name__ == "__main__":
    main()
