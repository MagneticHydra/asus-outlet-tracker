# Cloudflare Worker: free scheduler and Discord HTTP interactions

This Worker replaces the paid-hosting proposal. It uses Cloudflare Workers Free Cron Triggers to dispatch the existing GitHub Actions scraper every 15 minutes. It does not run a permanent process and does not keep a Discord Gateway connection open.

## Why this is the zero-cost route

Cloudflare Workers Free currently includes 100,000 requests/day, 100 Workers, five Cron Triggers per account, and 10 ms CPU per invocation. This Worker only makes a small GitHub API request on each scheduled invocation. Cloudflare's free signup advertises no credit card requirement. No paid plan, trial credit, or billing method is needed for this design.

## Secrets

Set these as Worker secrets (not in source control):

- `GITHUB_TOKEN`: fine-grained token for this repository with Actions: write.
- `DISCORD_PUBLIC_KEY`: public key from the Discord Developer Portal.
- `DISCORD_APPLICATION_ID`: application ID from the Developer Portal.

The Discord HTTP interaction endpoint is `https://YOUR-WORKER.workers.dev/discord`.

## Deploy

1. Create a Cloudflare account on the Free plan.
2. From this repository, install Wrangler and authenticate: `npx wrangler login`.
3. Add the three secrets using `npx wrangler secret put SECRET_NAME`.
4. Deploy with `npx wrangler deploy`.
5. Check `https://YOUR-WORKER.workers.dev/health`.
6. In Discord Developer Portal, set the Interactions Endpoint URL to the Worker `/discord` URL. Discord will validate the PING response and Ed25519 signature verification.
7. Register the `check` and `trackerstatus` slash commands for the application. Both are administrator-only in the Worker handler.

## Important trade-offs

- The app does **not** show as an online Gateway bot. Discord sends slash commands to the Worker over HTTPS instead. The slash commands still work.
- Existing product and price notifications continue to use the configured Discord webhooks in GitHub Actions; this preserves existing message IDs and channel routing.
- The GitHub Actions scraper remains the actual Python runtime. Cloudflare only triggers it, so the 10 ms CPU cap is not a problem.
- The old GitHub Actions schedule should be removed only after the Cloudflare Cron Trigger has been deployed and a scheduled dispatch has been verified.
- There is no promise of an SLA on the free tier. It is free, but subject to Cloudflare's published limits and service availability.

## Commands

- `/check`: dispatch a scrape unless another workflow run is already queued or running.
- `/trackerstatus`: report the latest workflow run.
