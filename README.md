# ASUS India Outlet Tracker — scraper prototype

## Current tracker features
- Checks the official ASUS India refurbished outlet on a 15-minute GitHub Actions schedule (best effort).
- Tracks product name, product code, category, current/original price, listing description, product image and availability.
- Extracts CPU, GPU, RAM, storage, display, Wi-Fi and weight only when the official outlet description explicitly states them.
- Detects new listings, price drops, price increases, restocks and unavailable/removal changes.
- Retains products that disappear from the page so a returning product can be recognised by its product code.
- Maintains editable Discord product cards and separate event notifications.
- Saves the current snapshot in `data/latest.json`, comparison state in `data/history.json`, and Discord message IDs in `data/discord_messages.json`.

## Run on Windows
1. Install Python 3.11 or newer.
2. Open Command Prompt in this folder.
3. Run:
   ```bat
   py -m pip install -r requirements.txt
   py scraper.py --debug
   ```

## Important limitations
ASUS can change its page markup or the information included in each product description. Missing hardware specifications are left blank or labelled as not specified; the tracker does not guess them. Product images and product copy are taken from the official outlet listing. The tracker does not request individual product pages, log in, bypass CAPTCHAs, or evade bot protections.

Availability times are based on when the tracker observed a change, not an exact ASUS inventory timestamp. GitHub Actions schedules are best effort and can run late during platform load.


## Persistent Discord product cards

The tracker keeps one editable product card per item in its matching category channel only. The `#new-listings-restocks` channel is an event-only feed and receives only new-listing, restock and listing-return notices. It does not mirror every product card. Hardware fields are populated only when
the official outlet description explicitly includes them; otherwise the card says the detail
was not specified in the outlet description.

The card is edited in place when its price, extracted specifications, image or availability changes. A product
that disappears from the outlet listing is retained as unavailable; if it returns with the
same product code, the existing card turns green again. A missing listing is shown in yellow
as recently removed for two hours, then red as temporarily unavailable. A product still shown
on ASUS with a Notify Me/unavailable state is shown red immediately. All transition times are
based on tracker observations, not exact ASUS inventory timestamps.

Derived specifications are saved in `data/product_details.json`. Discord message IDs and
lifecycle timestamps are stored in `data/discord_messages.json`, allowing future runs to edit
the same messages. Existing alert messages created before the persistent message index was
saved cannot be edited by the tracker.

Category channels hold the persistent product cards. `#new-listings-restocks` receives only new-listing, restock and listing-return event notices. The dedicated price-drop, price-hike, and unavailable channels receive short event notifications with the configured role mentions. The scheduled check is every 15 minutes, subject to GitHub Actions
schedule delays or missed runs during periods of high load.

## Discord notifications

The GitHub Actions workflow maintains product cards only in the category channels. The `#new-listings-restocks` channel is reserved for new-listing, restock and listing-return notifications; price changes and unavailable events go to their own event channels. The initial baseline and no-change runs do not send
event notifications. If no webhook is configured, that destination is safely skipped.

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

The notifier creates one rich editable card per product in its category channel only. The main `#new-listings-restocks` channel is an event-only feed for new listings, restocks and listing returns. Event notices are sent to the configured category and event channels. It validates webhook URLs before sending. It does not create Discord servers or channels; those must exist before their webhooks can be configured.


## Long-term price history

The tracker maintains `data/price_history.json` separately from the latest comparison snapshot. It records an initial price, every observed price change, and a daily checkpoint when the price has stayed unchanged. Each product archive keeps its lowest and highest recorded prices. Persistent Discord cards use this archive to show the recorded low, the gap from today's price, the number of observations, and a compact recent-price sparkline. These are tracker-recorded values from the date the archive began; they are not a claim of ASUS's full historical pricing.


## Public price dashboard

A responsive static dashboard lives in `docs/index.html` and is published with GitHub
Pages using the **GitHub Actions** source. The scheduled ASUS outlet workflow uploads and
deploys the `docs/` site after a successful scrape; it also copies the newest generated
`data/price_leaderboard.json` into `docs/data/price_leaderboard.json`.

The dashboard provides product search, category filters, price and savings sorting, recorded-low
markers, and individual product detail views. Detail views include available extracted specs,
the ASUS product overview, dated price-history charts, and recent observations. Price history
is limited to what the tracker has actually observed since its archive began. The static site
uses no paid hosting, API key, or third-party analytics.

## Hosted Discord scheduler (Railway free plan)

The repository includes a small Discord control bot that keeps a Gateway connection open and dispatches the existing GitHub Actions workflow every 15 minutes. This replaces reliance on GitHub's best-effort `schedule` trigger while preserving the existing Python scraper, product enrichment, webhook routing, message IDs, history and GitHub Pages dashboard.

**Migration status:** this first deployment stage adds the real Discord bot as the online scheduler and admin control surface. Existing product cards and alert messages are still sent/edited by the current Discord webhooks inside GitHub Actions, so their message IDs and channels remain untouched. Switching those notification messages to the bot account is a separate migration step; it requires a one-time card re-post/migration and is not claimed to be completed by this scheduler.

The bot exposes two administrator-only slash commands:
- `/check` dispatches a check immediately, unless a tracker run is already queued or running.
- `/trackerstatus` reports the latest workflow run.

### Railway environment variables

Deploy this repository as a Python service on Railway and set these variables in the service's Variables tab:

- `DISCORD_BOT_TOKEN`: the bot token from the Discord Developer Portal.
- `GITHUB_TOKEN`: a fine-grained personal access token for this repository with **Actions: write** permission.
- `GITHUB_REPOSITORY`: `MagneticHydra/asus-outlet-tracker` (optional; this is the default).
- `GITHUB_WORKFLOW_FILE`: `test-scraper.yml` (optional; this is the default).
- `GITHUB_REF`: `main` (optional; this is the default).
- `DISCORD_GUILD_ID`: the Discord server ID (recommended for immediate slash-command sync).
- `CHECK_INTERVAL_MINUTES`: `15` (optional; minimum accepted interval is 5).

Railway's Railpack detects the Python project from `requirements.txt` and starts `main.py`. Do not configure a Railway Cron Job; this must be a continuously running service so the Discord Gateway connection stays open.

Invite the bot to the server with the `bot` and `applications.commands` scopes. It only needs the permissions required to connect and expose administrator-only commands; the existing notification webhooks continue to send and edit the current product cards during this first migration stage.

**Migration safety:** the GitHub Actions `schedule` trigger is intentionally retained as a fallback until the Railway bot is deployed and verified. Once the hosted bot has successfully dispatched recurring checks, remove the `schedule` block from `.github/workflows/test-scraper.yml` to avoid duplicate polling. Never put the Discord bot token or GitHub token in source control or chat.

Railway's Free plan currently provides $5 of monthly resource usage and no credit-card requirement. Actual consumption depends on the bot's measured memory, CPU and network use; check the Railway Usage page after deployment. If the allowance is exhausted, services stop until the next billing cycle. This is a free-tier deployment target, not an uptime SLA.

