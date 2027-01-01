# ASUS India Outlet Tracker — scraper prototype

## Current tracker features
- Target runtime after Cloudflare deployment: poll the public ASUS outlet catalogue once per minute and dispatch the full tracker only when visible product data changes. This is near-real-time event-triggered scraping, not a true ASUS webhook.
- Tracks product name, product code, category, current/original price, listing description, product image and availability.
- Extracts CPU, GPU, RAM, storage, display, Wi-Fi and weight from explicit outlet copy first, then fills gaps from official ASUS model-spec pages when the listing model can be matched safely.
- Detects new listings, price drops, price increases, restocks and unavailable/removal changes.
- Retains products that disappear from the page so a returning product can be recognised by its product code.
- Rotates through up to eight official ASUS product-page checks per scrape. A separate warning appears only after two consecutive HTTP 404/410 responses; HTTP 403, 429, network errors and off-domain redirects remain unknown and never change stock availability.
- Publishes a separate dashboard archive for explicit Notify Me/unavailable listings, recently removed listings and products confirmed absent across multiple successful checks. Archive prices are labelled as last-observed prices, never current offers.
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
ASUS can change its page markup or the information included in each product description. The tracker first uses the official outlet description, then may consult an official ASUS.com/ROG Tech Specs page for a supported model family. A public-page field is accepted only when the expected model variant is present and the field maps unambiguously to that variant; ambiguous CPU, GPU or memory options remain blank. Exact verified refurbished-SKU page data has the highest priority, followed by explicit outlet copy and then the public ASUS model table. Missing hardware specifications stay blank; the tracker does not guess. Some refurbished-store pages return HTTP 403 to GitHub-hosted runners, so public model pages are a fallback rather than a guarantee. The tracker does not log in, bypass CAPTCHAs, or evade bot protections.

Product-page verification is deliberately conservative and rate-limited. It checks only HTTPS ASUS-hosted links, follows normal redirects, and checks a small rotating batch on each scrape. A 404/410 response is considered suspicious only after two consecutive checks; a successful response clears the warning. HTTP 403/429, server errors, timeouts and external redirects are inconclusive. This is a link-health signal, not proof of stock status or counterfeit/fake inventory.

Availability times are based on when the tracker observed a change, not an exact ASUS inventory timestamp. GitHub Actions schedules are best effort and can run late during platform load.


## Persistent Discord product cards

The tracker keeps one editable product card per item in its matching category channel only. The `#new-listings-restocks` channel is an event-only feed and receives only new-listing, restock and listing-return notices. It does not mirror every product card. Hardware fields use explicit outlet copy and, where safely matched, official ASUS model-spec tables; any field without reliable evidence remains not specified.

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

Category channels hold the persistent product cards. `#new-listings-restocks` receives only new-listing, restock and listing-return event notices. The dedicated price-drop, price-hike, and unavailable channels receive short event notifications with the configured role mentions. During migration, GitHub Actions still has its 15-minute fallback schedule. Once the Cloudflare one-minute source-change monitor is deployed and verified, that fixed schedule should be removed so full tracker runs happen only after detected ASUS page changes (or manual dispatch).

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

The dashboard provides a System Status panel for scrape freshness, the latest workflow result, catalogue totals, product-page verification and privacy-safe Discord delivery summaries. The separate public status JSON does not include tokens, webhook URLs, Discord user IDs or personal watchlist terms.

The dashboard provides separate Available and Sold out & past listings views, product search, category and condition filters, archive-status filters, price-range filtering, sorting, recorded-low markers, and individual product detail views. The historical archive distinguishes an explicit ASUS Notify Me/unavailable state from a listing that disappeared from the outlet; absence alone is not labelled sold out. Removed listings include their last-seen date and last-observed price, clearly marked as historical. Detail views include available extracted specs, the ASUS product overview, dated price-history charts, and recent observations. Price history
is limited to what the tracker has actually observed since its archive began. The static site
uses no paid hosting, API key, or third-party analytics.

## Zero-cost Cloudflare scheduler

See [`cloudflare-worker/README.md`](cloudflare-worker/README.md) for the Cloudflare Workers Free scheduler and Discord HTTP interactions setup. This is the intended $0 hosting route; it does not require a permanently running VM or a paid plan.

<!-- Cloudflare runtime-secret redeploy check -->
