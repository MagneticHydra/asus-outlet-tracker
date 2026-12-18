# ASUS India Outlet Tracker — scraper prototype

## What this first version does
- Fetches the official ASUS India refurbished outlet once per run.
- Attempts to extract product name, part number, current/original price, product URL and Buy/Notify Me state.
- Saves a JSON snapshot to `data/latest.json`.
- Optional `--debug` saves the fetched HTML and links for selector debugging.

## Run on Windows
1. Install Python 3.11 or newer.
2. Open Command Prompt in this folder.
3. Run:
   ```bat
   py -m pip install -r requirements.txt
   py scraper.py --debug
   ```

## Important limitations
This is a first-pass diagnostic scraper. ASUS may change its page markup or render some fields dynamically.
The script has not yet been validated against a live run from your computer. If it reports zero products or misses fields,
share `data/links_debug.txt` and the product-card portion of `data/outlet_debug.html` (remove any personal/session data first).

The script does not log in, bypass CAPTCHAs, evade bot protections, or make repeated rapid requests.
It makes one request each time you run it.

## Next milestones
1. Validate extraction against a real response.
2. Add SQLite history and reliable change detection.
3. Add Discord bot + role subscriptions.
4. Deploy scheduled checks on a free hosting option, subject to that provider's current limits.


## Persistent Discord product cards

The tracker keeps one editable product card per item in its matching category channel and in
`#new-listings-restocks`. The cards show the current price and discount, ASUS refurbished
condition, product code, CPU, GPU, RAM, storage, display, product image, and direct ASUS links
when those details are available from the official product page.

The card is edited in place when its price or availability changes. A product that disappears
from the outlet listing is retained as unavailable; if it returns with the same product code,
the existing card turns green again. The first two hours after an unavailable transition are
shown in yellow as recently removed; later checks show the unavailable state in red. These
elapsed times are observed by the tracker, not exact ASUS stock timestamps.

Technical details are cached in `data/product_details.json` for up to 90 days. Discord message
IDs and lifecycle timestamps are stored in `data/discord_messages.json` so future runs can edit
the same messages. The first run after this feature is deployed creates cards for all products
currently tracked; older alert messages cannot be edited because their message IDs were not
saved by the previous notifier.

The category channels and `#new-listings-restocks` hold the persistent cards. The dedicated
price-drop, price-hike, and unavailable channels receive short event notifications with the
configured role mentions. The scheduled check is every 15 minutes, subject to GitHub Actions
schedule delays or missed runs during periods of high load.

## Discord notifications

The GitHub Actions workflow can send event embeds to category-specific Discord channels.
It sends notifications only for detected changes; the initial baseline and no-change runs
do not send alerts. If no webhook is configured, notifications are safely skipped.

### Configure GitHub Actions secrets

In the repository, open **Settings → Secrets and variables → Actions → New repository secret**.
Create the following secrets using Discord webhook URLs:

- `DISCORD_WEBHOOK_VIVOBOOK`
- `DISCORD_WEBHOOK_ZENBOOK`
- `DISCORD_WEBHOOK_TUF`
- `DISCORD_WEBHOOK_ROG`
- `DISCORD_WEBHOOK_AIO`
- `DISCORD_WEBHOOK_OTHER`

Each URL should be a webhook for the matching Discord channel. You may instead configure
one `DISCORD_WEBHOOK_URL` as a shared fallback channel.

Optional category-role mentions can be configured with numeric Discord role IDs:

- `DISCORD_ROLE_VIVOBOOK`
- `DISCORD_ROLE_ZENBOOK`
- `DISCORD_ROLE_TUF`
- `DISCORD_ROLE_ROG`
- `DISCORD_ROLE_AIO`
- `DISCORD_ROLE_OTHER`

### General alert channels and event roles

The notifier can mirror events into four general alert channels. These webhook secrets should
contain the URL for their matching channel:

- `DISCORD_WEBHOOK_NEW_LISTINGS_RESTOCKS` → `#new-listings-restocks`
- `DISCORD_WEBHOOK_PRICE_DROPS` → `#price-drops`
- `DISCORD_WEBHOOK_PRICE_HIKES` → `#price-hikes`
- `DISCORD_WEBHOOK_UNAVAILABLE` → `#unavailable`

Users can optionally subscribe to the first three event types with separate Discord roles.
Create these roles in Discord, then add their numeric role IDs as repository Actions secrets:

- `DISCORD_ROLE_NEW_LISTINGS_RESTOCKS` → role for `#new-listings-restocks` (new listings and restocks)
- `DISCORD_ROLE_PRICE_DROPS` → role for `#price-drops`
- `DISCORD_ROLE_PRICE_HIKES` → role for `#price-hikes`

When configured, the notifier pings the matching event role in its general alert channel.
Category roles continue to be pinged separately in product-category channels. The `#unavailable`
channel currently receives alerts without a dedicated event-role ping.

Only explicitly configured numeric role IDs are allowed to be mentioned. Do not commit webhook
URLs, bot tokens, or other secrets to this repository. If a webhook URL is exposed, delete/regenerate
that webhook in Discord immediately.

The notifier batches up to 10 event embeds per Discord message and validates webhook URLs
before sending. It does not create Discord servers or channels; those must exist before
their webhooks can be configured.
