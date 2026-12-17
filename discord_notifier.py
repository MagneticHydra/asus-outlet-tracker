#!/usr/bin/env python3
"""Route ASUS outlet events to Discord category webhooks."""
from __future__ import annotations
import json, os, sys
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlparse
import requests

EVENTS_FILE = Path("data/events.json")
CATEGORIES = ("vivobook", "zenbook", "tuf", "rog", "aio", "other")
TITLES = {"new_listing":"New refurbished listing","price_drop":"Price drop","price_hike":"Price increase","restock":"Back in stock","became_unavailable_or_notify":"Now unavailable / Notify Me"}
COLORS = {"new_listing":0x3498DB,"price_drop":0x2ECC71,"price_hike":0xE67E22,"restock":0x1ABC9C,"became_unavailable_or_notify":0x95A5A6}

def webhook_for(category, environ=None):
    env = environ if environ is not None else os.environ
    category = category if category in CATEGORIES else "other"
    value = env.get(f"DISCORD_WEBHOOK_{category.upper()}") or env.get("DISCORD_WEBHOOK_URL")
    if not value: return None
    parsed = urlparse(value)
    if parsed.scheme != "https" or parsed.hostname not in {"discord.com","discordapp.com"} or not parsed.path.startswith("/api/webhooks/"):
        raise ValueError(f"Invalid Discord webhook URL configured for {category}")
    return value

def role_for(category, environ=None):
    env = environ if environ is not None else os.environ
    category = category if category in CATEGORIES else "other"
    role_id = env.get(f"DISCORD_ROLE_{category.upper()}","").strip()
    return role_id if role_id.isdigit() else None

def money(value):
    return f"₹{value:,.0f}" if isinstance(value,(int,float)) else "Unknown"

def make_embed(event):
    kind = event.get("type","unknown")
    product = event.get("product") or {}
    name = str(product.get("name") or "ASUS refurbished product")[:256]
    category = str(product.get("category") or "other").lower()
    url = product.get("url") or ""
    parsed = urlparse(url) if isinstance(url,str) else urlparse("")
    safe_url = url if parsed.scheme == "https" and ((parsed.hostname or "").lower() == "asus.com" or (parsed.hostname or "").lower().endswith(".asus.com")) else None
    details = []
    if kind in {"price_drop","price_hike"}:
        details.extend([f"Previous: {money(event.get('old_price_inr'))}",f"Current: {money(event.get('new_price_inr'))}",f"Difference: {money(event.get('difference_inr'))}"])
    elif kind == "new_listing":
        details.append(f"Price: {money(product.get('price_inr'))}")
    elif kind == "restock":
        details.extend(["The listing changed from Notify Me/unavailable to Buy.",f"Price: {money(product.get('price_inr'))}"])
    elif kind == "became_unavailable_or_notify":
        details.append("The listing changed from Buy to Notify Me/unavailable.")
    details.append(f"Category: {category.upper()}")
    if product.get("part_number"): details.append(f"Part number: {str(product['part_number'])[:80]}")
    embed = {"title":TITLES.get(kind,"ASUS outlet update"),"description":f"**{name}**\n"+"\n".join(details),"color":COLORS.get(kind,0x5865F2)}
    if safe_url: embed["url"] = safe_url
    if event.get("checked_at"): embed["timestamp"] = event["checked_at"]
    return embed

def build_payload(events, category, role_id=None):
    payload = {"embeds":[make_embed(event) for event in events[:10]],"allowed_mentions":{"parse":[],"roles":[]}}
    if role_id:
        payload["content"] = f"<@&{role_id}>"
        payload["allowed_mentions"]["roles"] = [role_id]
    return payload

def send_events(events, environ=None):
    env = environ if environ is not None else os.environ
    grouped = defaultdict(list)
    for event in events:
        product = event.get("product") or {}
        category = str(product.get("category") or "other").lower()
        grouped[category if category in CATEGORIES else "other"].append(event)
    sent = 0
    for category, category_events in grouped.items():
        webhook = webhook_for(category,env)
        if not webhook:
            print(f"No Discord webhook configured for {category}; skipped {len(category_events)} event(s).")
            continue
        role_id = role_for(category,env)
        for start in range(0,len(category_events),10):
            batch = category_events[start:start+10]
            response = requests.post(webhook,params={"wait":"true"},json=build_payload(batch,category,role_id),timeout=20)
            if response.status_code == 429: raise RuntimeError("Discord rate limit reached; retry on the next scheduled run.")
            response.raise_for_status()
            sent += len(batch)
    return sent

def main():
    if not EVENTS_FILE.exists():
        print("No data/events.json found; nothing to notify."); return
    try:
        data = json.loads(EVENTS_FILE.read_text(encoding="utf-8"))
    except (OSError,json.JSONDecodeError) as exc:
        print(f"Could not read events file: {exc}",file=sys.stderr); sys.exit(1)
    if data.get("baseline_created"):
        print("Initial baseline only; Discord notifications suppressed."); return
    events = data.get("events",[])
    if not events:
        print("No product changes; no Discord notifications needed."); return
    print(f"Discord notifications sent for {send_events(events)} event(s).")

if __name__ == "__main__":
    main()
