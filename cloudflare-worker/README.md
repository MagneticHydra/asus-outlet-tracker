# Cloudflare Worker: genuinely free scheduler + Discord HTTP interactions

This is the **$0 hosting route**. It uses Cloudflare Workers Free Cron Triggers to dispatch the existing GitHub Actions scraper every 15 minutes. It does not run a permanent process, require a credit card, or use a paid trial.

## Free-tier fit

Current Cloudflare Workers Free limits include 100,000 requests/day, five Cron Triggers per account, and 10 ms CPU per invocation. The scheduled Worker only checks GitHub's recent workflow runs and dispatches a workflow when no run is active, so it is a tiny request handler rather than a scraper. The actual Python scraper continues to run in GitHub Actions.

Cloudflare advertises free signup without a credit card. Do not upgrade to Workers Paid or add a paid subscription.

## Worker secrets

Set these in Cloudflare Dashboard → Workers & Pages → your Worker → Settings → Variables and Secrets:

- `GITHUB_TOKEN`: fine-grained token for this repository with **Actions: write**.
- `DISCORD_PUBLIC_KEY`: public key from Discord Developer Portal → General Information.
- `DISCORD_APPLICATION_ID`: application ID from Discord Developer Portal → General Information.

Keep all three secret values out of GitHub source and chat.

## Deploy

1. Create a Cloudflare account using the Free plan. Do not select a paid plan.
2. Install Node.js on a computer and run `npx wrangler login` from the repository directory.
3. Add the secrets:
   - `npx wrangler secret put GITHUB_TOKEN`
   - `npx wrangler secret put DISCORD_PUBLIC_KEY`
   - `npx wrangler secret put DISCORD_APPLICATION_ID`
4. Deploy from the repository root: `npx wrangler deploy`.
5. Open the deployed `/health` URL. It should return `{"ok":true,"service":"asus-outlet-tracker-scheduler"}`.
6. Set Discord Developer Portal → General Information → Interactions Endpoint URL to `https://YOUR-WORKER.workers.dev/discord`. The Worker validates Ed25519 signatures and answers Discord's PING handshake.
7. Register the slash commands once. With Node.js installed, set `DISCORD_BOT_TOKEN` and `DISCORD_APPLICATION_ID` in your local terminal, then run:
   `node cloudflare-worker/register-commands.mjs`
8. Install the Discord application into the server with the `applications.commands` scope.

## Commands

- `/check`: dispatches a scrape unless another workflow run is already queued or running.
- `/trackerstatus`: reports the latest workflow run.
- Both commands are restricted to server administrators.

## Honest trade-offs

- This is a Discord **HTTP interactions app**, not a Gateway-connected bot. It can provide slash commands and send follow-up responses, but it will not show an online presence or listen to arbitrary server messages.
- Existing product cards and price/restock notifications continue using the configured Discord webhooks inside GitHub Actions. This preserves all current channels and message IDs.
- The GitHub Actions scraper remains the Python runtime. Cloudflare only schedules and dispatches it.
- Keep the GitHub Actions schedule disabled only after Cloudflare Cron has been deployed and a scheduled dispatch has been verified. Until then, the existing schedule is a fallback.
- Free hosting has no uptime SLA. It is $0 within published free limits, not a promise that the service can never be interrupted.
