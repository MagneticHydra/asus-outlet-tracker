#!/usr/bin/env python3
"""Send a clearly labelled Discord delivery test without changing tracker data."""
from discord_notifier import send_events

TEST_EVENT = {
    "type": "new_listing",
    "product": {
        "name": "TEST ONLY — ASUS outlet tracker notification",
        "category": "vivobook",
        "part_number": "TRACKER-TEST",
        "price_inr": 1,
        "url": "https://www.asus.com/in/deals/outlet/",
    },
}

if __name__ == "__main__":
    print("Sending TEST ONLY notification to Vivobook and New Listings & Restocks channels.")
    sent = send_events([TEST_EVENT])
    print(f"Discord test completed; {sent} event deliveries accepted by Discord.")
