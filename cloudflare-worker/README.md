# Cloudflare Worker: free scheduler + personal Discord watchlists

This Worker is the source-change monitor and Discord interactions layer. It checks the visible ASUS India refurbished-outlet catalogue once per minute, stores the last observed catalogue fingerprint in Cloudflare KV, and dispatches the full GitHub Actions scraper only when that visible content changes (or for the initial sync). It also handles slash commands, stores each person's watchlist in Cloudflare KV and sends private watch alerts by Discord DM. This is event-triggered scraping driven by near-real-time polling, not a true ASUS webhook: ASUS does not expose a public stock/price webhook on the outlet pages we inspected, so detection can lag by up to about one poll interval plus workflow startup.

## Cloudflare setup

1. Create a Cloudflare account on the Free plan. Do not select a paid plan.
2. From the repository root, install/use Node.js and run `npx wrangler login`.
3. Create the watchlist KV namespace:
   ~~~bash
   npx wrangler kv namespace create WATCHLISTS
   ~~~
4. Copy the namespace ID from the command output into wrangler.toml, replacing REPLACE_WITH_WATCHLISTS_KV_NAMESPACE_ID.
5. Set Worker secrets:
   ~~~bash
   npx wrangler secret put GITHUB_TOKEN
   npx wrangler secret put DISCORD_PUBLIC_KEY
   npx wrangler secret put DISCORD_APPLICATION_ID
   npx wrangler secret put DISCORD_BOT_TOKEN
   npx wrangler secret put WATCH_EVENTS_TOKEN
   ~~~
   - GITHUB_TOKEN: fine-grained token for this repository with Actions: write.
   - DISCORD_PUBLIC_KEY and DISCORD_APPLICATION_ID: from Discord Developer Portal → General Information.
   - DISCORD_BOT_TOKEN: bot token for the same Discord application. Never commit or share it.
   - WATCH_EVENTS_TOKEN: a new random secret shared with the GitHub Actions workflow. Generate one locally:
   ~~~bash
   node -e "console.log(require('crypto').randomBytes(32).toString('hex'))"
   ~~~
6. Deploy from the repository root with `npx wrangler deploy`.
7. Open https://YOUR-WORKER.workers.dev/health. It returns service health plus boolean readiness checks for the scheduler, Discord interactions, KV watchlist storage and DM delivery. It never returns secret values.
8. In Discord Developer Portal → General Information, set Interactions Endpoint URL to https://YOUR-WORKER.workers.dev/discord.
9. Add the application to your server with both applications.commands and bot scopes. For the one-time Discord cleanup, temporarily grant the bot **View Channel**, **Read Message History** and **Manage Messages** in the product-category and old event channels. The migration uses the saved canonical message IDs from `data/discord_messages.json`: it preserves each indexed editable product card, deletes older tracker cards with the same exact product code (including cards posted by retired tracker webhooks), and removes known legacy event embeds from the four dedicated event channels even when those alerts were posted by an application bot instead of a configured webhook. It preserves unrelated messages and skips ambiguous product IDs. Once the migration reports complete in the **One-time Discord cleanup** GitHub Actions workflow, you can remove those temporary permissions; the bot otherwise only needs to open/send private DMs.
10. Register commands once from a local Windows PowerShell terminal. Set the two local environment variables, then run:
    ~~~powershell
    $env:DISCORD_BOT_TOKEN="YOUR_BOT_TOKEN"
    $env:DISCORD_APPLICATION_ID="YOUR_APPLICATION_ID"
    node cloudflare-worker/register-commands.mjs
    ~~~
    Close the terminal afterward so the token is not left in that session.

## GitHub Actions secrets

In GitHub → repository Settings → Secrets and variables → Actions, add:

- WATCH_EVENTS_TOKEN: the same random value configured on the Worker. The **One-time Discord cleanup** workflow uses the canonical deployed Worker URL configured in `.github/workflows/cleanup-legacy-discord.yml` and checks `/health` for the expected cleanup version before deleting anything. The workflow uses the existing category and legacy event webhook secrets to identify the channels. Routine tracker runs do not invoke cleanup.

This token is separate from the existing Discord webhook secrets. Until it and the Worker are configured, personal watch alerts remain disabled; existing category and event-channel notifications continue as before.

## Commands

- /help: privately show Nakime command help in a structured Discord embed.
- /watch model: add a personal watch. Up to 20 entries per Discord user.
- /unwatch model: remove that exact saved entry.
- /watchlist: view your own saved entries.
- /check and /trackerstatus: admin-only scheduler controls.

Watchlist commands work in the server and reply privately. Each list is keyed by the Discord user ID, not by a shared channel or role. Matching checks the product name, ASUS product code, category and verified specification fields. All query words must match; model names and product codes work best. Matching events are sent as private DMs.

## Personal DM limitations

Discord must allow the bot to DM the member. A member may need to share the server with the bot and allow server-member DMs. If DMs are blocked, the watchlist remains saved but that alert cannot be delivered. The Worker reports such delivery failures in its logs; it does not post personal watch terms in public channels.

The event endpoint accepts only requests with the shared bearer secret. It sends tracked product events and suppresses duplicate event/user deliveries for 45 days. The authenticated `/cleanup-legacy-events` endpoint uses the same shared bearer secret to run a resumable, one-time cleanup. It scans only channels resolved from configured ASUS tracker webhooks, preserves the canonical product-card IDs supplied from the repository message index, deletes older product-card copies with the same exact product code, and removes messages with known historical event titles from the dedicated event channels regardless of whether the author was a webhook or application bot. Cleanup progress is stored in a versioned KV key. The dedicated manual workflow advances the scan in bounded requests until it is complete; if a workflow run stops early, manually dispatch it again to resume. Routine tracker runs never invoke historical cleanup. Up to 25 DMs are sent per request; larger batches continue on the next workflow retry. The watchlist is capped at 20 entries per user. The event matcher scans up to 500 saved user lists per run; empty lists are deleted when a user removes their final entry.

## Change-monitor behavior

- The Cloudflare Cron Trigger runs once per minute (`* * * * *`) and fetches the ASUS outlet catalogue page with cache bypass headers.
- The Worker strips scripts/styles/markup, fingerprints the visible catalogue text (including product codes, prices and Buy/Notify Me labels), and compares it with the last successful observation in KV.
- An unchanged page causes **no GitHub Actions run**. A changed page queues a full tracker run; if a workflow is already queued/running, the change stays pending and is dispatched when that run finishes.
- The first successful poll performs one full sync to align the current Discord cards.
- This cannot detect a change before ASUS exposes it publicly, and it cannot guarantee millisecond delivery. The practical target is detection within one minute plus GitHub workflow startup and Discord delivery time.
- During migration, leave the existing GitHub Actions `schedule` enabled until the Worker is deployed and its `/health` endpoint plus a real change-triggered dispatch have been verified. After that, remove the `schedule` block from `.github/workflows/test-scraper.yml`; keep `workflow_dispatch` for manual/admin checks.
- /check: manually dispatches a scrape unless another workflow run is already queued or running.
- /trackerstatus: reports the latest workflow run.
- Both scheduler controls are restricted to server administrators.
- This is a Discord HTTP interactions app, not a Gateway-connected bot. It has slash commands and private follow-up messages, but no online presence and no arbitrary message listener.
- Existing product cards and public event notifications continue using the configured Discord webhooks inside GitHub Actions.
- Keep the GitHub Actions schedule enabled only during migration. Once the Cloudflare one-minute source-change monitor is deployed and a change-triggered dispatch is verified, remove the GitHub Actions `schedule` trigger so the full scraper no longer runs on a fixed interval. Cloudflare Free hosting has no uptime SLA.
