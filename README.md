# ASUS India Outlet Tracker — scraper prototype

## Current tracker features
- Target runtime after Cloudflare deployment: poll the public ASUS outlet catalogue once per minute and dispatch the full tracker only when visible product data changes. This is near-real-time event-triggered scraping, not a true ASUS webhook.
- Tracks product name, product code, category, current/original price, listing description, product image and availability.
- Extracts CPU, GPU, RAM, storage, display, Wi-Fi and weight from explicit outlet copy first, then fills gaps from official ASUS model-spec pages when the listing model can be matched safely.
- Detects new listings, price drops, price increases, restocks and unavailable/removal changes.
- Retains products that disappear from the page so a returning product can be recognised by its product code.
- Rotates through up to eight official ASUS product-page checks per scrape. A separate warning appears only after two consecutive HTTP 404/410 responses; HTTP 403, 429, network errors and off-domain redirects remain unknown and never change stock availability.
- Publishes a separate dashboard archive for explicit Notify Me/unavailable listings, recently removed listings and products confirmed absent across multiple successful checks. Archive prices are labelled as last-observed prices, never current offers.
- Maintains one canonical editable Discord product card per model; price and availability changes edit that same message.
- Saves the current snapshot in `data/latest.json`, comparison state in `data/history.json`, and Discord message IDs in `data/discord_messages.json`.
- Nakime provides `/help` for command guidance, personal `/watch` lists, and administrator-only tracker controls.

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

The tracker keeps exactly one canonical editable product card per model in its matching category channel. There are no new public event embeds in `#new-listings-restocks`, `#price-drops`, `#price-hikes` or `#unavailable`. Old event-channel webhook secrets may remain in repository settings, but routine tracker runs no longer use them.

The canonical card is edited in place when price, specifications, image or availability changes. This keeps the current availability state in the same message instead of leaving an older “Available” embed above a newer “Unavailable” embed. If a product is reclassified into a different category, the tracker creates its card in the correct category first and then deletes its previously tracked card from the old category.

A product that disappears from the outlet listing is retained in its existing card as recently removed or not listed, depending on confirmation age. If it returns with the same product code, that same card updates again. An explicit ASUS Notify Me/unavailable state is shown directly in the card. All transition times are based on tracker observations, not exact ASUS inventory timestamps.

Derived specifications are saved in `data/product_details.json`. Discord message IDs and lifecycle timestamps are stored in `data/discord_messages.json`, allowing future runs to edit the same messages. The one-time Cloudflare Worker reconciliation uses those saved canonical message IDs as the source of truth: it preserves exactly one indexed editable category card per part number, removes bot/webhook duplicates for tracked SKUs even when older cards were posted by the retired Nakime app, and removes bot/webhook/app-authored notifications from the four retired event channels (including component-based messages that Discord returns without traditional embed metadata), while leaving human-authored messages untouched. The tracker scrape already carries forward products missing from the outlet into `latest.json`, so the normal `discord_notifier.py` pass edits their canonical cards to the appropriate recently-removed / not-listed state instead of dropping them. It does not delete unrelated messages or guess when a product has ambiguous canonical IDs. The reconciliation is resumable and its completion state is stored in Cloudflare KV. The one-time production reconciliation runs after a successful **ASUS outlet tracker** sync so the canonical product cards are refreshed first. After it reports complete, the workflow is manual-only; routine tracker runs do not scan Discord history. That workflow advances the scan in bounded batches until complete; if it stops early, run it again to resume. The bot needs temporary View Channel, Read Message History and Manage Messages permissions in the relevant channels until the migration reports complete.

Personal watchlist alerts remain separate and can still be delivered privately by DM when the Cloudflare Worker and GitHub Actions watchlist secrets are configured.

## Discord notifications

The GitHub Actions workflow maintains one editable product card per model in its category channel. Every scrape edits that same message when observed price, specifications or availability changes. Public event-channel embeds and public event-role pings are disabled so users do not see stale status posts. Product cards are edited silently; they do not create a new message or role ping on each change.

### Configure GitHub Actions secrets

In the repository, open **Settings → Secrets and variables → Actions → New repository secret**. Add the category webhook URLs:

- `DISCORD_WEBHOOK_VIVOBOOK`
- `DISCORD_WEBHOOK_ZENBOOK`
- `DISCORD_WEBHOOK_TUF`
- `DISCORD_WEBHOOK_ROG`
- `DISCORD_WEBHOOK_AIO`
- `DISCORD_WEBHOOK_OTHER`

Each URL should be a webhook for the matching category channel. You may instead configure one `DISCORD_WEBHOOK_URL` as a shared fallback channel.

### Legacy event-channel secrets

The old `DISCORD_WEBHOOK_NEW_LISTINGS_RESTOCKS`, `DISCORD_WEBHOOK_PRICE_DROPS`, `DISCORD_WEBHOOK_PRICE_HIKES` and `DISCORD_WEBHOOK_UNAVAILABLE` secrets are used only by the **One-time Discord cleanup** workflow to locate the old channels. Keep them until the cleanup reports that it has scanned all four event channels and removed the historical alerts. They do not cause any new event messages to be posted. Once verified complete, those webhook secrets and event-role secrets can be removed.

Do not commit webhook URLs, bot tokens or other secrets to this repository. If a webhook URL is exposed, delete/regenerate that webhook in Discord immediately.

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
