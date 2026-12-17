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
