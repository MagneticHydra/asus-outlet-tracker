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

Optional role mentions can be configured with numeric Discord role IDs:

- `DISCORD_ROLE_VIVOBOOK`
- `DISCORD_ROLE_ZENBOOK`
- `DISCORD_ROLE_TUF`
- `DISCORD_ROLE_ROG`
- `DISCORD_ROLE_AIO`
- `DISCORD_ROLE_OTHER`

Only the explicitly configured role is allowed to be mentioned. Do not commit webhook URLs,
bot tokens, or other secrets to this repository. If a webhook URL is exposed, delete/regenerate
that webhook in Discord immediately.

The notifier batches up to 10 event embeds per Discord message and validates webhook URLs
before sending. It does not create Discord servers or channels; those must exist before
their webhooks can be configured.


### General alert channels

In addition to the six category channels, the notifier can mirror events into four general
alert channels. Add these repository secrets, each containing the webhook URL for its channel:

- `DISCORD_WEBHOOK_NEW_LISTINGS_RESTOCKS` → `#new-listings-restocks`
- `DISCORD_WEBHOOK_PRICE_DROPS` → `#price-drops`
- `DISCORD_WEBHOOK_PRICE_HIKES` → `#price-hikes`
- `DISCORD_WEBHOOK_UNAVAILABLE` → `#unavailable`

Each event is sent to its category channel (with that category's optional role mention)
and its matching general alert channel (without an extra role ping). This avoids duplicate
role notifications. Configure the category and general channel webhook secrets separately.
