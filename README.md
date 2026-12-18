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

## Discord-first listing and offer alerts

The Discord tracker also sends a dedicated **REMOVED FROM OUTLET** event to #unavailable after a product is absent from two consecutive successful catalogue checks. A single missed check is ignored. If the product later returns to the outlet, the tracker sends **LISTING BACK ON OUTLET** to #new-listings-restocks. This is separate from a true **BACK IN STOCK** event, which is reserved for an observed Notify Me/unavailable → Buy transition.

### Public offers and coupon monitoring

offer_monitor.py checks public offer information on:
- ASUS India Store: https://www.asus.com/in/store/
- ASUS refurbished offers: https://www.asus.com/in/microsite/promo/refurbished-offers.html
- HDFC Bank ASUS offers: https://www.hdfc.bank.in/ps/offers/electronics/asus

Offer cards are kept in Discord and edited in place only when a dedicated offers webhook is configured. Matching offers are shown on relevant category product cards. A public coupon code is displayed only when the source page explicitly publishes one. The tracker does not generate or guess codes.

Offer eligibility is labelled carefully:
- A promotion that explicitly says it applies to any refurbished laptop can be shown as a refurbished-product offer.
- Offers from a refurbished-specific programme are shown with a reminder to check model and registration terms.
- Bank, EMI, family and model-specific promotions are shown with their scope and a warning when refurbished eligibility is not confirmed.
- A source that fails to load or returns no parseable offer text does not cause its stored offers to be retired.
- An offer is marked no longer listed only after two successful non-empty source parses fail to find it, or after its explicitly stated validity date has passed.

Offer cards are disabled unless DISCORD_WEBHOOK_OFFERS is configured. They never fall back to #new-listings-restocks. To publish offer cards separately, create an #offers-coupons channel, create a webhook for it, and add its URL as the repository Actions secret DISCORD_WEBHOOK_OFFERS.
