const API = "https://api.github.com";
const OWNER = "MagneticHydra";
const REPOSITORY = "asus-outlet-tracker";
const WORKFLOW = "test-scraper.yml";
const BRANCH = "main";
const DASHBOARD_URL = "https://magnetichydra.github.io/asus-outlet-tracker/";

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json; charset=utf-8" },
  });
}

function hexToBytes(hex, expectedBytes) {
  if (
    typeof hex !== "string" ||
    !new RegExp("^[0-9a-f]{" + expectedBytes * 2 + "}$", "i").test(hex)
  ) {
    throw new Error("Invalid hexadecimal value");
  }
  const out = new Uint8Array(expectedBytes);
  for (let i = 0; i < out.length; i++) {
    out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

async function verifyDiscordRequest(request, rawBody, publicKey) {
  const signature = request.headers.get("X-Signature-Ed25519");
  const timestamp = request.headers.get("X-Signature-Timestamp");
  if (!signature || !timestamp || !publicKey) return false;
  const timestampSeconds = Number(timestamp);
  if (!Number.isFinite(timestampSeconds) || Math.abs(Date.now() / 1000 - timestampSeconds) > 300) {
    return false;
  }

  try {
    const key = await crypto.subtle.importKey(
      "raw",
      hexToBytes(publicKey, 32),
      { name: "Ed25519" },
      false,
      ["verify"],
    );
    const message = new TextEncoder().encode(timestamp + rawBody);
    return await crypto.subtle.verify(
      { name: "Ed25519" },
      key,
      hexToBytes(signature, 64),
      message,
    );
  } catch {
    return false;
  }
}

function githubHeaders(env) {
  if (!env.GITHUB_TOKEN) throw new Error("GITHUB_TOKEN secret is missing");
  return {
    Accept: "application/vnd.github+json",
    Authorization: "Bearer " + env.GITHUB_TOKEN,
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "asus-outlet-tracker",
  };
}


const LEGACY_EVENT_CLEANUP_KEY = "migration:legacy-discord-cards:v7";
const LEGACY_EVENT_WEBHOOK_NAMES = new Set([
  "new_listings_restocks",
  "price_drops",
  "price_hikes",
  "unavailable",
]);
const LEGACY_EVENT_EMBED_TITLES = new Set([
  "🆕 Product Added",
  "🟢 Product Back in Stock",
  "🔄 Listing Back on Outlet",
  "📉 Price Drop",
  "📈 Price Increase",
  "⚪ Listing Removed",
  "⚠️ Now Unavailable",
]);
const LEGACY_CLEANUP_MAX_PAGES_PER_REQUEST = 2;
const LEGACY_CLEANUP_MAX_INDIVIDUAL_DELETES_PER_REQUEST = 5;
const DISCORD_BULK_DELETE_MAX_AGE_MS = 14 * 24 * 60 * 60 * 1000;

function parseDiscordWebhookUrl(value) {
  let url;
  try {
    url = new URL(String(value || ""));
  } catch {
    return null;
  }
  if (url.protocol !== "https:" ||
      !["discord.com", "discordapp.com"].includes(url.hostname.toLowerCase())) {
    return null;
  }
  const match = url.pathname.match(/^\/api\/webhooks\/(\d+)\/([^/]+)\/?$/);
  if (!match) return null;
  return { id: match[1], token: decodeURIComponent(match[2]) };
}

async function discordBotApi(path, env, options = {}) {
  if (!env.DISCORD_BOT_TOKEN) throw new Error("Discord bot token is not configured.");
  const headers = {
    Authorization: "Bot " + env.DISCORD_BOT_TOKEN,
    ...(options.headers || {}),
  };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";

  for (let attempt = 0; attempt < 4; attempt += 1) {
    const response = await fetch("https://discord.com/api/v10" + path, {
      ...options,
      headers,
    });
    const raw = response.status === 204 ? "" : await response.text();
    let body = null;
    if (raw) {
      try { body = JSON.parse(raw); } catch { body = { message: raw.slice(0, 200) }; }
    }
    if (response.ok) return body;

    if (response.status === 429 && attempt < 3) {
      const bodyDelay = Number(body?.retry_after);
      const headerDelay = Number(response.headers.get("Retry-After"));
      const retryMs = Number.isFinite(bodyDelay) && bodyDelay > 0
        ? bodyDelay * 1000
        : Number.isFinite(headerDelay) && headerDelay > 0
          ? headerDelay * 1000
          : 500 * (2 ** attempt);
      await new Promise((resolve) => setTimeout(resolve, Math.min(Math.max(retryMs, 250), 8000)));
      continue;
    }

    const code = body && typeof body.code === "number" ? body.code : null;
    const detail = body && body.message ? String(body.message) : "Discord API request failed";
    if (response.status === 403 || code === 50013) {
      throw new Error(
        "Discord bot is missing channel permissions. Grant it View Channel, Read Message History, and Manage Messages in the ASUS tracker channels. (" +
        detail + ")",
      );
    }
    if (response.status === 429) {
      throw new Error("Discord rate limit reached after automatic backoff; saved cleanup progress will resume on the next run.");
    }
    throw new Error("Discord API HTTP " + response.status + ": " + detail);
  }
  throw new Error("Discord rate limit reached after automatic backoff; saved cleanup progress will resume on the next run.");
}

function productCodeFromMessage(message) {
  const embeds = Array.isArray(message?.embeds) ? message.embeds : [];
  for (const embed of embeds) {
    const fields = Array.isArray(embed?.fields) ? embed.fields : [];
    for (const field of fields) {
      const label = String(field?.name || "")
        .replace(/[^A-Za-z0-9]+/g, " ")
        .trim()
        .toLowerCase();
      if (!["product code", "part number", "part no"].includes(label)) continue;
      const match = String(field?.value || "").toUpperCase()
        .match(/\b[A-Z0-9]{3,}(?:-[A-Z0-9]{2,})+\b/);
      if (match) return match[0];
    }

    // Older tracker versions placed "Product code: ..." in the description.
    const descriptionMatch = String(embed?.description || "").toUpperCase()
      .match(/(?:PRODUCT\s+CODE|PART\s+(?:NUMBER|NO\.?))\s*[:：]\s*([A-Z0-9]{3,}(?:-[A-Z0-9]{2,})+)/);
    if (descriptionMatch) return descriptionMatch[1];
  }
  return null;
}

function hasTrackerProductCardSignature(message) {
  const embeds = Array.isArray(message?.embeds) ? message.embeds : [];
  return embeds.some((embed) =>
    String(embed?.footer?.text || "").trim() === "ASUS India • Refurbished Outlet Tracker"
  );
}

function isBotOrWebhookAuthored(message) {
  return Boolean(
    message?.webhook_id ||
    message?.application_id ||
    message?.author?.bot === true
  );
}

function isLegacyTrackerEventMessage(message, webhookIds, canonicalMessageIds, isLegacyEventChannel = false) {
  if (!message) return false;
  if (canonicalMessageIds.has(String(message.id || ""))) return false;
  const embeds = Array.isArray(message.embeds) ? message.embeds : [];
  const knownEventTitle = embeds.some((embed) =>
    LEGACY_EVENT_EMBED_TITLES.has(String(embed?.title || ""))
  );

  // The four event channels are retired, dedicated alert feeds. Remove old
  // bot/webhook/application posts there even when Discord returns a v2
  // components message with no traditional embeds or title metadata.
  if (isLegacyEventChannel) {
    return knownEventTitle || isBotOrWebhookAuthored(message);
  }

  return webhookIds.has(String(message.webhook_id || "")) && knownEventTitle;
}

function isDuplicateTrackerProductCard(message, webhookIds, canonicalProductCards) {
  if (!message) return false;
  const trackerAuthored =
    webhookIds.has(String(message.webhook_id || "")) ||
    hasTrackerProductCardSignature(message) ||
    isBotOrWebhookAuthored(message);
  if (!trackerAuthored) return false;

  // A bot/webhook post with an exact SKU already covered by the canonical
  // index is a duplicate unless it is the one saved live category card.
  const productCode = productCodeFromMessage(message);
  if (!productCode) return false;
  const canonicalMessageId = canonicalProductCards?.[productCode];
  return Boolean(canonicalMessageId && String(message.id || "") !== String(canonicalMessageId));
}

function cleanupChannelDiagnostics(state) {
  return Object.entries(state.channels || {}).map(([channelId, channel]) => ({
    channel_id: channelId,
    channel_name: String(channel.channel_name || ""),
    webhook_names: Array.isArray(channel.webhook_names) ? channel.webhook_names : [],
    legacy_event_channel: Boolean(channel.legacy_event_channel),
    scanned: Number(channel.scanned || 0),
    deleted: Number(channel.deleted || 0),
    legacy_event_messages_matched: Number(channel.legacy_event_messages_matched || 0),
    legacy_event_titles_seen: Array.isArray(channel.legacy_event_titles_seen)
      ? channel.legacy_event_titles_seen
      : [],
    done: channel.done === true,
  }));
}

async function handleLegacyEventCleanupRequest(request, env) {
  if (!env.WATCH_EVENTS_TOKEN) {
    return json({ error: "Legacy cleanup authentication is not configured." }, 503);
  }
  const authorization = request.headers.get("Authorization") || "";
  if (!constantTimeEqual(authorization, "Bearer " + env.WATCH_EVENTS_TOKEN)) {
    return json({ error: "Unauthorized" }, 401);
  }
  if (!env.DISCORD_BOT_TOKEN || !env.WATCHLISTS) {
    return json({ error: "Discord bot token or KV storage is not configured." }, 503);
  }

  const declaredLength = Number(request.headers.get("Content-Length") || 0);
  if (declaredLength > 64 * 1024) return json({ error: "Request body is too large." }, 413);
  const rawBody = await request.text();
  if (new TextEncoder().encode(rawBody).length > 64 * 1024) {
    return json({ error: "Request body is too large." }, 413);
  }

  let payload;
  try { payload = JSON.parse(rawBody); } catch {
    return json({ error: "Invalid JSON" }, 400);
  }
  const supplied = payload && typeof payload.webhooks === "object" && !Array.isArray(payload.webhooks)
    ? payload.webhooks
    : {};
  const webhookEntries = Object.entries(supplied)
    .filter(([, value]) => typeof value === "string" && value.trim());
  if (!webhookEntries.length || webhookEntries.length > 16) {
    return json({ error: "Supply between 1 and 16 configured ASUS Discord webhook URLs." }, 400);
  }
  const suppliedCanonicalCards = payload && typeof payload.canonical_product_cards === "object" &&
    !Array.isArray(payload.canonical_product_cards) ? payload.canonical_product_cards : {};
  const canonicalProductCards = {};
  for (const [partNumber, messageId] of Object.entries(suppliedCanonicalCards)) {
    const code = String(partNumber || "").trim().toUpperCase();
    const id = String(messageId || "").trim();
    if (/^[A-Z0-9]{3,}(?:-[A-Z0-9]{2,})+$/.test(code) && /^\d{5,30}$/.test(id)) {
      canonicalProductCards[code] = id;
    }
  }

  try {
    const stored = await env.WATCHLISTS.get(LEGACY_EVENT_CLEANUP_KEY, "json");
    const state = stored && typeof stored === "object"
      ? { ...stored, channels: { ...(stored.channels || {}) } }
      : { completed: false, channels: {}, scanned: 0, deleted: 0, duplicate_cards_deleted: 0 };
    if (state.completed) {
      return json({
        complete: true,
        already_complete: true,
        scanned: Number(state.scanned || 0),
        deleted: Number(state.deleted || 0),
        duplicate_cards_deleted: 0,
        total_duplicate_cards_deleted: Number(state.duplicate_cards_deleted || 0),
        channels: cleanupChannelDiagnostics(state),
      });
    }

    const channelWebhookIds = new Map();
    const channelWebhookNames = new Map();
    const channelNames = new Map();
    const legacyEventChannelIds = new Set();
    for (const [name, value] of webhookEntries) {
      const parsed = parseDiscordWebhookUrl(value);
      if (!parsed) throw new Error("A configured " + name + " value is not a valid Discord webhook URL.");
      const info = await discordBotApi(
        "/webhooks/" + encodeURIComponent(parsed.id) + "/" + encodeURIComponent(parsed.token),
        env,
      );
      const channelId = String(info?.channel_id || "");
      if (!/^\d{5,30}$/.test(channelId)) {
        throw new Error("Discord did not return a valid channel for configured webhook " + name + ".");
      }
      if (!channelWebhookIds.has(channelId)) channelWebhookIds.set(channelId, new Set());
      if (!channelWebhookNames.has(channelId)) channelWebhookNames.set(channelId, new Set());
      channelWebhookIds.get(channelId).add(parsed.id);
      channelWebhookNames.get(channelId).add(name);
      if (LEGACY_EVENT_WEBHOOK_NAMES.has(name)) legacyEventChannelIds.add(channelId);
      if (!channelNames.has(channelId)) {
        const channel = await discordBotApi("/channels/" + encodeURIComponent(channelId), env);
        channelNames.set(channelId, String(channel?.name || ""));
      }
    }

    for (const [channelId, ids] of channelWebhookIds) {
      const current = state.channels[channelId] && typeof state.channels[channelId] === "object"
        ? state.channels[channelId]
        : { before: null, done: false, scanned: 0, deleted: 0, webhook_ids: [] };
      current.webhook_ids = [...new Set([...(current.webhook_ids || []), ...ids])];
      current.webhook_names = [...new Set([...(current.webhook_names || []), ...(channelWebhookNames.get(channelId) || [])])];
      current.channel_name = channelNames.get(channelId) || current.channel_name || "";
      current.legacy_event_channel = Boolean(current.legacy_event_channel || legacyEventChannelIds.has(channelId));
      current.legacy_event_titles_seen = Array.isArray(current.legacy_event_titles_seen) ? current.legacy_event_titles_seen : [];
      current.legacy_event_messages_matched = Number(current.legacy_event_messages_matched || 0);
      current.canonical_product_cards = {
        ...(current.canonical_product_cards || {}),
        ...canonicalProductCards,
      };
      state.channels[channelId] = current;
    }

    let pagesThisRequest = 0;
    let scannedThisRequest = 0;
    let deletedThisRequest = 0;
    let duplicateCardsDeletedThisRequest = 0;
    let individualDeletesThisRequest = 0;

    for (const [channelId, channelState] of Object.entries(state.channels)) {
      if (channelState.done || pagesThisRequest >= LEGACY_CLEANUP_MAX_PAGES_PER_REQUEST) continue;
      const webhookIds = new Set((channelState.webhook_ids || []).map(String));
      const canonicalMessageIds = new Set(
        Object.values(channelState.canonical_product_cards || {}).map(String),
      );

      while (!channelState.done && pagesThisRequest < LEGACY_CLEANUP_MAX_PAGES_PER_REQUEST) {
        let path = "/channels/" + encodeURIComponent(channelId) + "/messages?limit=100";
        if (channelState.before) path += "&before=" + encodeURIComponent(channelState.before);
        const messages = await discordBotApi(path, env);
        pagesThisRequest += 1;

        if (!Array.isArray(messages)) throw new Error("Discord returned an invalid channel-history response.");
        if (!messages.length) {
          channelState.done = true;
          await env.WATCHLISTS.put(LEGACY_EVENT_CLEANUP_KEY, JSON.stringify(state));
          break;
        }

        const duplicateTargetIds = new Set(
          messages
            .filter((message) => isDuplicateTrackerProductCard(
              message, webhookIds, channelState.canonical_product_cards,
            ))
            .map((message) => String(message.id)),
        );
        const legacyEventTargetIds = new Set(
          messages
            .filter((message) => isLegacyTrackerEventMessage(
              message, webhookIds, canonicalMessageIds, Boolean(channelState.legacy_event_channel),
            ))
            .map((message) => String(message.id)),
        );
        channelState.legacy_event_messages_matched =
          Number(channelState.legacy_event_messages_matched || 0) + legacyEventTargetIds.size;
        if (channelState.legacy_event_channel) {
          const seenTitles = new Set(channelState.legacy_event_titles_seen || []);
          for (const message of messages) {
            for (const embed of (Array.isArray(message?.embeds) ? message.embeds : [])) {
              const title = String(embed?.title || "").trim();
              if (title && seenTitles.size < 12) seenTitles.add(title);
            }
          }
          channelState.legacy_event_titles_seen = [...seenTitles];
        }
        const targets = messages.filter((message) =>
          legacyEventTargetIds.has(String(message.id)) ||
          duplicateTargetIds.has(String(message.id)),
        );
        const recent = [];
        const older = [];
        const bulkCutoff = Date.now() - DISCORD_BULK_DELETE_MAX_AGE_MS;
        for (const message of targets) {
          const timestamp = Date.parse(message.timestamp || "");
          if (Number.isFinite(timestamp) && timestamp >= bulkCutoff) recent.push(message);
          else older.push(message);
        }

        if (recent.length === 1) {
          await discordBotApi(
            "/channels/" + encodeURIComponent(channelId) + "/messages/" + encodeURIComponent(recent[0].id),
            env,
            { method: "DELETE" },
          );
          deletedThisRequest += 1;
          channelState.deleted = Number(channelState.deleted || 0) + 1;
        } else if (recent.length > 1) {
          await discordBotApi(
            "/channels/" + encodeURIComponent(channelId) + "/messages/bulk-delete",
            env,
            { method: "POST", body: JSON.stringify({ messages: recent.map((message) => String(message.id)) }) },
          );
          deletedThisRequest += recent.length;
          channelState.deleted = Number(channelState.deleted || 0) + recent.length;
        }

        const remainingIndividualBudget = LEGACY_CLEANUP_MAX_INDIVIDUAL_DELETES_PER_REQUEST -
          individualDeletesThisRequest;
        const olderToDelete = older.slice(0, Math.max(0, remainingIndividualBudget));
        for (const message of olderToDelete) {
          await discordBotApi(
            "/channels/" + encodeURIComponent(channelId) + "/messages/" + encodeURIComponent(message.id),
            env,
            { method: "DELETE" },
          );
          individualDeletesThisRequest += 1;
          deletedThisRequest += 1;
          channelState.deleted = Number(channelState.deleted || 0) + 1;
        }

        scannedThisRequest += messages.length;
        channelState.scanned = Number(channelState.scanned || 0) + messages.length;
        state.scanned = Number(state.scanned || 0) + messages.length;
        state.deleted = Number(state.deleted || 0) + (recent.length + olderToDelete.length);
        const duplicateDeletedOnPage = [...recent, ...olderToDelete]
          .filter((message) => duplicateTargetIds.has(String(message.id))).length;
        duplicateCardsDeletedThisRequest += duplicateDeletedOnPage;
        channelState.duplicate_cards_deleted =
          Number(channelState.duplicate_cards_deleted || 0) + duplicateDeletedOnPage;
        state.duplicate_cards_deleted =
          Number(state.duplicate_cards_deleted || 0) + duplicateDeletedOnPage;

        // If a page contains more old messages than this invocation can safely
        // delete, keep its cursor unchanged. Already-deleted entries disappear
        // from the next page fetch, so a later invocation can finish the page.
        if (olderToDelete.length < older.length) {
          await env.WATCHLISTS.put(LEGACY_EVENT_CLEANUP_KEY, JSON.stringify(state));
          return json({
            complete: false,
            scanned: scannedThisRequest,
            deleted: deletedThisRequest,
            duplicate_cards_deleted: duplicateCardsDeletedThisRequest,
            total_scanned: state.scanned,
            total_deleted: state.deleted,
            total_duplicate_cards_deleted: Number(state.duplicate_cards_deleted || 0),
            pending: true,
            channels: cleanupChannelDiagnostics(state),
          });
        }

        channelState.before = String(messages[messages.length - 1].id || "");
        if (messages.length < 100) channelState.done = true;
        await env.WATCHLISTS.put(LEGACY_EVENT_CLEANUP_KEY, JSON.stringify(state));
      }
    }

    state.completed = Object.values(state.channels).length > 0 &&
      Object.values(state.channels).every((channel) => channel.done === true);
    if (state.completed) state.completed_at = new Date().toISOString();
    await env.WATCHLISTS.put(LEGACY_EVENT_CLEANUP_KEY, JSON.stringify(state));
    return json({
      complete: Boolean(state.completed),
      scanned: scannedThisRequest,
      deleted: deletedThisRequest,
      duplicate_cards_deleted: duplicateCardsDeletedThisRequest,
      total_scanned: Number(state.scanned || 0),
      total_deleted: Number(state.deleted || 0),
      total_duplicate_cards_deleted: Number(state.duplicate_cards_deleted || 0),
      channels_complete: Object.values(state.channels).filter((channel) => channel.done).length,
      channels_total: Object.values(state.channels).length,
      pending: !state.completed,
      channels: cleanupChannelDiagnostics(state),
    });
  } catch (error) {
    console.error("Legacy Discord event cleanup failed:", String(error.message || error));
    return json({ error: String(error.message || error).slice(0, 350) }, 503);
  }
}

async function recentRuns(env) {
  const url =
    API + "/repos/" + OWNER + "/" + REPOSITORY +
    "/actions/workflows/" + WORKFLOW + "/runs?branch=" + BRANCH + "&per_page=10";
  const response = await fetch(url, { headers: githubHeaders(env) });
  if (!response.ok) {
    throw new Error("GitHub run lookup failed (HTTP " + response.status + ")");
  }
  const data = await response.json();
  return Array.isArray(data.workflow_runs) ? data.workflow_runs : [];
}

async function dispatchIfIdle(env) {
  const runs = await recentRuns(env);
  const active = runs.find(
    (run) => run.status === "queued" || run.status === "in_progress",
  );
  if (active) return { dispatched: false, active };

  const response = await fetch(
    API + "/repos/" + OWNER + "/" + REPOSITORY +
      "/actions/workflows/" + WORKFLOW + "/dispatches",
    {
      method: "POST",
      headers: {
        ...githubHeaders(env),
        "content-type": "application/json",
      },
      body: JSON.stringify({ ref: BRANCH }),
    },
  );

  if (response.status !== 204) {
    throw new Error("GitHub workflow dispatch failed (HTTP " + response.status + ")");
  }
  return { dispatched: true };
}


const OUTLET_URL = "https://www.asus.com/in/deals/outlet/";
const OUTLET_MONITOR_STATE_KEY = "monitor:asus-outlet:v1";
const MAX_OUTLET_HTML_CHARS = 4_000_000;

function normalizeOutletText(html) {
  return String(html || "")
    .replace(/<(script|style|noscript|svg)\b[^>]*>[\s\S]*?<\/\1\s*>/gi, " ")
    .replace(/<!--[\s\S]*?-->/g, " ")
    .replace(/<[^>]*>/g, " ")
    .replace(/&nbsp;|&#160;/gi, " ")
    .replace(/&amp;/gi, "&")
    .replace(/&quot;/gi, '"')
    .replace(/&#39;|&apos;/gi, "'")
    .replace(/&#(\d+);/g, (_, value) => String.fromCodePoint(Number(value)))
    .replace(/\s+/g, " ")
    .trim();
}
async function fetchOutletFingerprint() {
  const response = await fetch(OUTLET_URL, {
    method: "GET",
    headers: {
      "User-Agent": "ASUSOutletTracker/1.0 (+https://github.com/MagneticHydra/asus-outlet-tracker)",
      "Accept": "text/html,application/xhtml+xml",
      "Accept-Language": "en-IN,en;q=0.9",
      "Cache-Control": "no-cache",
      "Pragma": "no-cache",
    },
    redirect: "follow",
    cache: "no-store",
  });
  if (!response.ok) {
    throw new Error("ASUS outlet fetch failed (HTTP " + response.status + ")");
  }
  const finalUrl = new URL(response.url || OUTLET_URL);
  if (finalUrl.protocol !== "https:" ||
      !(finalUrl.hostname === "asus.com" || finalUrl.hostname.endsWith(".asus.com"))) {
    throw new Error("ASUS outlet redirected outside an ASUS-owned HTTPS host.");
  }

  const html = await response.text();
  if (html.length < 1000 || html.length > MAX_OUTLET_HTML_CHARS) {
    throw new Error("ASUS outlet response size was outside the expected range.");
  }
  const visibleText = normalizeOutletText(html);
  if (!visibleText.includes("Refurbished Devices") || !/Part Number\s*:/i.test(visibleText)) {
    throw new Error("ASUS outlet response did not contain the expected catalogue markers.");
  }
  return sha256Hex(visibleText);
}

async function monitorOutletChanges(env) {
  if (!env.WATCHLISTS) throw new Error("WATCHLISTS KV binding is not configured.");

  const fingerprint = await fetchOutletFingerprint();
  const stored = await env.WATCHLISTS.get(OUTLET_MONITOR_STATE_KEY, "json");
  const state = stored && typeof stored === "object"
    ? { ...stored }
    : { last_seen_fingerprint: null, pending_change: false };

  const changed = state.last_seen_fingerprint !== fingerprint;
  if (changed) {
    state.last_seen_fingerprint = fingerprint;
    state.pending_change = true;
    state.change_detected_at = new Date().toISOString();
    await env.WATCHLISTS.put(OUTLET_MONITOR_STATE_KEY, JSON.stringify(state));
  }

  if (!state.pending_change) {
    return { changed: false, dispatched: false, pending: false };
  }

  const dispatch = await dispatchIfIdle(env);
  if (!dispatch.dispatched) {
    console.log(
      "ASUS outlet change is queued until the active tracker run finishes.",
    );
    return {
      changed,
      dispatched: false,
      pending: true,
      active_run_id: dispatch.active?.id || null,
    };
  }

  // Only clear the pending flag if no newer poll has stored a different page
  // fingerprint while this dispatch was in flight.
  const latest = await env.WATCHLISTS.get(OUTLET_MONITOR_STATE_KEY, "json");
  const committed = latest && typeof latest === "object" ? { ...latest } : state;
  if (committed.last_seen_fingerprint === fingerprint) {
    committed.pending_change = false;
    committed.last_dispatched_fingerprint = fingerprint;
    committed.last_dispatched_at = new Date().toISOString();
    delete committed.change_detected_at;
    await env.WATCHLISTS.put(OUTLET_MONITOR_STATE_KEY, JSON.stringify(committed));
  }

  console.log(changed
    ? "ASUS outlet content changed; tracker workflow dispatched."
    : "A previously detected ASUS outlet change was dispatched.");
  return { changed, dispatched: true, pending: false };
}

async function sendInteractionFollowup(applicationId, token, content) {
  const response = await fetch(
    "https://discord.com/api/v10/webhooks/" + applicationId + "/" + token,
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        content,
        allowed_mentions: { parse: [] },
      }),
    },
  );
  if (!response.ok) {
    console.error("Discord follow-up failed:", response.status);
  }
}



const WATCHLIST_PREFIX = "watchlist:";
const MAX_WATCH_ITEMS = 20;
const MAX_WATCH_QUERY_LENGTH = 80;
const MAX_WATCH_EVENTS_PER_REQUEST = 50;
const MAX_WATCH_DMS_PER_REQUEST = 25;

function normalizeWatchQuery(value) {
  return String(value || "")
    .normalize("NFKD")
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim()
    .replace(/\s+/g, " ");
}

function watchMatches(query, product) {
  const terms = normalizeWatchQuery(query).split(" ").filter(Boolean);
  const specs = Object.values(product?.specs || {}).join(" ");
  const haystack = normalizeWatchQuery([
    product?.name, product?.part_number, product?.category, specs,
  ].filter(Boolean).join(" "));
  return terms.length > 0 && terms.every((term) => haystack.includes(term));
}

function watchlistKey(userId) {
  return WATCHLIST_PREFIX + userId;
}

async function readWatchlist(env, userId) {
  if (!env.WATCHLISTS) throw new Error("Watchlist storage is not configured yet.");
  const value = await env.WATCHLISTS.get(watchlistKey(userId), "json");
  return value && Array.isArray(value.items) ? value : { items: [] };
}

async function writeWatchlist(env, userId, watchlist) {
  if (!env.WATCHLISTS) throw new Error("Watchlist storage is not configured yet.");
  if (!watchlist.items.length) {
    await env.WATCHLISTS.delete(watchlistKey(userId));
    return;
  }
  await env.WATCHLISTS.put(watchlistKey(userId), JSON.stringify(watchlist));
}

function interactionOption(interaction, name) {
  return (interaction.data?.options || []).find((option) => option.name === name)?.value;
}

const OUTLET_CATALOGUE_CACHE_KEY = "catalogue:asus-outlet:v1";
const OUTLET_CATALOGUE_CACHE_MS = 2 * 60 * 1000;

function autocompleteProductName(product) {
  let name = String(product?.name || "").trim();
  if (!name || name.toLowerCase() === "hot pick") {
    const match = String(product?.description || "").match(/Refurbished Devices\s+([^;]+)/i);
    if (match) name = match[1].trim();
  }
  return name
    .replace(/;\s*Copilot\\+ PC.*$/i, "")
    .replace(/\s*\\(Refurbished[^)]*\\)\s*$/i, "")
    .trim() || "ASUS refurbished product";
}

async function readOutletCatalogue(env) {
  if (!env.WATCHLISTS) return [];
  const cached = await env.WATCHLISTS.get(OUTLET_CATALOGUE_CACHE_KEY, "json");
  return cached && Array.isArray(cached.products) ? cached.products : [];
}

async function refreshOutletCatalogue(env) {
  if (!env.WATCHLISTS) return [];
  const cached = await env.WATCHLISTS.get(OUTLET_CATALOGUE_CACHE_KEY, "json");
  if (cached && Array.isArray(cached.products) &&
      Date.now() - Number(cached.cached_at || 0) < OUTLET_CATALOGUE_CACHE_MS) {
    return cached.products;
  }

  try {
    const response = await fetch(
      API + "/repos/" + OWNER + "/" + REPOSITORY + "/contents/data/history.json?ref=" + BRANCH,
      { headers: githubHeaders(env), cache: "no-store" },
    );
    if (!response.ok) {
      throw new Error("GitHub catalogue lookup failed (HTTP " + response.status + ")");
    }
    const file = await response.json();
    if (typeof file.content !== "string" || file.encoding !== "base64") {
      throw new Error("GitHub returned an unsupported catalogue format.");
    }
    const binary = atob(file.content.replace(/\s/g, ""));
    const bytes = Uint8Array.from(binary, (character) => character.charCodeAt(0));
    const history = JSON.parse(new TextDecoder().decode(bytes));
    const sourceProducts = history && history.products && typeof history.products === "object"
      ? Object.values(history.products)
      : [];
    const products = sourceProducts
      .filter((product) => product && !product.missing_from_outlet && (product.part_number || product.name))
      .map((product) => ({
        name: autocompleteProductName(product),
        part_number: String(product.part_number || "").trim(),
        category: String(product.category || ""),
        description: String(product.description || ""),
        availability: String(product.availability || "unknown"),
        price_inr: typeof product.price_inr === "number" ? product.price_inr : null,
      }));
    await env.WATCHLISTS.put(
      OUTLET_CATALOGUE_CACHE_KEY,
      JSON.stringify({ products, cached_at: Date.now() }),
      { expirationTtl: 600 },
    );
    return products;
  } catch (error) {
    console.warn("Could not refresh ASUS catalogue for autocomplete:", String(error.message || error));
    return cached && Array.isArray(cached.products) ? cached.products : [];
  }
}

const MODEL_CATEGORIES = [
  { name: "Vivobook", value: "vivobook" },
  { name: "Zenbook", value: "zenbook" },
  { name: "TUF", value: "tuf" },
  { name: "ROG", value: "rog" },
  { name: "All-in-One (AIO)", value: "aio" },
  { name: "Other", value: "other" },
];
const MODEL_CATEGORY_VALUES = new Set(MODEL_CATEGORIES.map((category) => category.value));

function savedItemCategory(item, products) {
  const storedCategory = normalizeWatchQuery(item?.category);
  if (MODEL_CATEGORY_VALUES.has(storedCategory)) return storedCategory;

  const savedQuery = normalizeWatchQuery(item?.query);
  if (!savedQuery) return "other";

  const matchedProduct = products.find((product) =>
    normalizeWatchQuery(product.part_number) === savedQuery ||
    normalizeWatchQuery(product.name) === savedQuery
  );
  if (matchedProduct) {
    const category = normalizeWatchQuery(matchedProduct.category);
    return MODEL_CATEGORY_VALUES.has(category) ? category : "other";
  }

  if (MODEL_CATEGORY_VALUES.has(savedQuery)) return savedQuery;
  return "other";
}

function modelAutocompleteChoices(products, query, selectedCategory, savedItems = [], savedOnly = false) {
  const normalizedQuery = normalizeWatchQuery(query);
  const terms = normalizedQuery.split(" ").filter(Boolean);
  const matches = (value) => {
    if (!terms.length) return true;
    const haystack = normalizeWatchQuery(value);
    return terms.every((term) => haystack.includes(term));
  };
  const category = normalizeWatchQuery(selectedCategory);
  if (!MODEL_CATEGORY_VALUES.has(category)) return [];

  const choices = [];
  const seen = new Set();
  const addChoice = (label, value) => {
    const cleanValue = String(value || "").trim().slice(0, 100);
    if (!cleanValue) return;
    const key = normalizeWatchQuery(cleanValue);
    if (seen.has(key)) return;
    seen.add(key);
    choices.push({ name: String(label || cleanValue).slice(0, 100), value: cleanValue });
  };

  if (savedOnly) {
    for (const item of savedItems) {
      const saved = String(item?.query || "").trim();
      if (saved && savedItemCategory(item, products) === category && matches(saved)) {
        addChoice("Saved: " + saved, saved);
      }
    }
    return choices.slice(0, 25);
  }

  const custom = String(query || "").trim().replace(/\s+/g, " ");
  const productChoiceLimit = custom.length >= 2 ? 24 : 25;
  for (const product of products) {
    if (normalizeWatchQuery(product.category || "other") !== category) continue;
    const partNumber = String(product.part_number || "").trim();
    const value = partNumber || product.name;
    const searchText = [product.name, partNumber, product.category, product.description].join(" ");
    if (!value || !matches(searchText)) continue;

    const status = product.availability === "available" ? "In stock" :
      product.availability === "sold_out_or_notify" ? "Notify me" : "Status unknown";
    const price = typeof product.price_inr === "number"
      ? " • ₹" + product.price_inr.toLocaleString("en-IN")
      : "";
    const suffix = (partNumber ? " • " + partNumber : "") + price + " • " + status;
    const label = String(product.name || "ASUS refurbished product").slice(0, Math.max(1, 100 - suffix.length)) + suffix;
    addChoice(label, value);
    if (choices.length >= productChoiceLimit) break;
  }

  if (custom.length >= 2 && !seen.has(normalizeWatchQuery(custom))) {
    addChoice("Use custom text: " + custom, custom);
  }

  return choices.slice(0, 25);
}

async function autocompleteWatchModel(interaction, env) {
  const command = interaction.data?.name;
  if (command !== "watch" && command !== "unwatch") return [];
  const options = interaction.data?.options || [];
  const focused = options.find((option) => option.name === "model" && option.focused);
  const query = String(focused?.value || "");
  const selectedCategory = String(options.find((option) => option.name === "category")?.value || "");
  if (!MODEL_CATEGORY_VALUES.has(normalizeWatchQuery(selectedCategory))) return [];

  if (command === "unwatch") {
    const userId = interaction.member?.user?.id || interaction.user?.id;
    let savedItems = [];
    if (userId) {
      const watchlist = await readWatchlist(env, userId);
      savedItems = watchlist.items;
    }
    const products = await readOutletCatalogue(env);
    return modelAutocompleteChoices(products, query, selectedCategory, savedItems, true);
  }

  const products = await readOutletCatalogue(env);
  return modelAutocompleteChoices(products, query, selectedCategory);
}

function helpCommandEmbed() {
  const spacer = () => ({ name: "\u200b", value: "\u200b", inline: false });
  return {
    title: "Nakime • Help Centre",
    description: "A quick guide to tracking ASUS India refurbished listings.",
    color: 0x5865f2,
    fields: [
      {
        name: "PERSONAL WATCHLIST",
        value: [
          "`/watch` — Follow a model and get matching updates by DM.",
          "",
          "`/watchlist` — View your saved models.",
          "",
          "`/unwatch` — Stop following a model.",
          "",
          "**Limit:** 20 models per member.",
        ].join("\n"),
        inline: false,
      },
      spacer(),
      {
        name: "LIVE PRODUCT CARDS",
        value: [
          "Browse the category channels:",
          "",
          "`#vivobook`  ·  `#zenbook`  ·  `#tuf`",
          "`#rog`  ·  `#aio`  ·  `#other`",
          "",
          "Each model has one live card. Nakime updates that same card when price or availability changes.",
        ].join("\n"),
        inline: false,
      },
      spacer(),
      {
        name: "ADMIN TOOLS",
        value: "`/check` — Run an outlet check now.\n\n`/trackerstatus` — See the latest tracker run.",
        inline: false,
      },
      spacer(),
      {
        name: "NOTIFICATIONS",
        value: "Watchlist commands reply privately. Matching updates are sent by DM, and card status reflects the latest successful tracker observation.",
        inline: false,
      },
    ],
    footer: {
      text: "ASUS India Outlet Tracker • Nakime",
    },
  };
}

async function runWatchCommand(command, interaction, env) {
  const userId = interaction.member?.user?.id || interaction.user?.id;
  if (!interaction.guild_id || !userId) {
    return "Use this command inside the ASUS tracker Discord server.";
  }

  const watchlist = await readWatchlist(env, userId);
  if (command === "watchlist") {
    if (!watchlist.items.length) {
      return "Your watchlist is empty. Use /watch with a model name or ASUS product code.";
    }
    const lines = watchlist.items.map((item, index) => (index + 1) + ". " + item.query);
    return "**Your ASUS watchlist (" + watchlist.items.length + "/" + MAX_WATCH_ITEMS + ")**\n" +
      lines.join("\n") +
      "\n\nI’ll DM you when a matching listing has a tracked update.";
  }

  const rawQuery = interactionOption(interaction, "model");
  const selectedCategory = normalizeWatchQuery(interactionOption(interaction, "category"));
  const normalized = normalizeWatchQuery(rawQuery);
  if (!MODEL_CATEGORY_VALUES.has(selectedCategory)) {
    return "Choose a model category first: Vivobook, Zenbook, TUF, ROG, AIO or Other.";
  }
  if (!rawQuery || String(rawQuery).trim().length < 2 || String(rawQuery).length > MAX_WATCH_QUERY_LENGTH || normalized.length < 2) {
    return "Enter a model name or ASUS product code between 2 and " + MAX_WATCH_QUERY_LENGTH + " characters.";
  }

  if (command === "watch") {
    const existing = watchlist.items.find((item) => normalizeWatchQuery(item.query) === normalized);
    if (existing) return "You’re already watching **" + existing.query + "**.";
    if (watchlist.items.length >= MAX_WATCH_ITEMS) {
      return "Your watchlist is full (" + MAX_WATCH_ITEMS + " models). Use /unwatch before adding another.";
    }
    watchlist.items.push({
      query: String(rawQuery).trim().replace(/\s+/g, " "),
      category: selectedCategory,
      added_at: new Date().toISOString(),
    });
    watchlist.updated_at = new Date().toISOString();
    await writeWatchlist(env, userId, watchlist);
    return "Added **" + String(rawQuery).trim() + "** to your watchlist. I’ll DM you when a matching ASUS listing changes.";
  }

  if (command === "unwatch") {
    const index = watchlist.items.findIndex((item) => normalizeWatchQuery(item.query) === normalized);
    if (index < 0) return "I couldn’t find **" + String(rawQuery).trim() + "** in your watchlist. Run /watchlist to see saved entries.";
    const removed = watchlist.items.splice(index, 1)[0];
    watchlist.updated_at = new Date().toISOString();
    await writeWatchlist(env, userId, watchlist);
    return "Removed **" + removed.query + "** from your watchlist.";
  }

  return "Unknown watchlist command.";
}

function constantTimeEqual(left, right) {
  if (typeof left !== "string" || typeof right !== "string" || left.length !== right.length) return false;
  let difference = 0;
  for (let index = 0; index < left.length; index++) {
    difference |= left.charCodeAt(index) ^ right.charCodeAt(index);
  }
  return difference === 0;
}

async function sha256Hex(value) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

function eventIdentity(event) {
  return [
    event.type,
    event.product_key || event.product?.part_number || event.product?.name || "",
    event.checked_at || "",
    event.old_price_inr ?? "",
    event.new_price_inr ?? "",
  ].join("|");
}

function safeAsusProductUrl(value) {
  try {
    const parsed = new URL(value);
    const host = parsed.hostname.toLowerCase();
    if (parsed.protocol !== "https:" || !(host === "asus.com" || host.endsWith(".asus.com"))) return null;
    return parsed.toString();
  } catch {
    return null;
  }
}

function watchEventEmbed(event) {
  const labels = {
    new_listing: "🆕 New ASUS listing",
    restock: "🟢 Back in stock",
    listing_reappeared: "🔄 Listing returned",
    price_drop: "📉 Price dropped",
    price_hike: "📈 Price increased",
    became_unavailable_or_notify: "⚠️ Now unavailable",
    listing_removed: "⚪ Removed from outlet",
  };
  const product = event.product || {};
  const embed = {
    title: labels[event.type] || "ASUS outlet update",
    description: String(product.name || "ASUS refurbished product").slice(0, 300),
    color: event.type === "price_drop" || event.type === "restock" ? 0x2ecc71 : 0x5865f2,
    fields: [],
    footer: { text: "ASUS India • Personal watchlist alert" },
  };
  if (event.type === "price_drop" || event.type === "price_hike") {
    embed.fields.push({
      name: "Price change",
      value: "₹" + Number(event.old_price_inr || 0).toLocaleString("en-IN") +
        " → ₹" + Number(event.new_price_inr || 0).toLocaleString("en-IN"),
    });
  } else if (typeof product.price_inr === "number") {
    embed.fields.push({ name: "Observed price", value: "₹" + product.price_inr.toLocaleString("en-IN") });
  }
  if (product.part_number) {
    embed.fields.push({ name: "ASUS product code", value: String(product.part_number).slice(0, 100) });
  }
  const url = safeAsusProductUrl(product.url);
  if (url) embed.url = url;
  return embed;
}

async function createAndSendWatchDm(userId, event, env) {
  const token = env.DISCORD_BOT_TOKEN;
  if (!token) throw new Error("Discord bot token is not configured.");
  const headers = { Authorization: "Bot " + token, "Content-Type": "application/json" };
  const channelResponse = await fetch("https://discord.com/api/v10/users/@me/channels", {
    method: "POST", headers, body: JSON.stringify({ recipient_id: userId }),
  });
  if (!channelResponse.ok) throw new Error("Could not open a DM channel (HTTP " + channelResponse.status + ").");
  const channel = await channelResponse.json();
  const messageResponse = await fetch(
    "https://discord.com/api/v10/channels/" + encodeURIComponent(channel.id) + "/messages",
    {
      method: "POST",
      headers,
      body: JSON.stringify({ embeds: [watchEventEmbed(event)], allowed_mentions: { parse: [] } }),
    },
  );
  if (!messageResponse.ok) throw new Error("Could not send a watchlist DM (HTTP " + messageResponse.status + ").");
}

async function listWatchers(env) {
  const watchers = [];
  let cursor;
  let scanned = 0;
  let pages = 0;
  do {
    const page = await env.WATCHLISTS.list({
      prefix: WATCHLIST_PREFIX, limit: 1000, ...(cursor ? { cursor } : {}),
    });
    const keys = Array.isArray(page.keys) ? page.keys : [];
    const selected = keys.slice(0, Math.max(0, 500 - scanned));
    scanned += selected.length;
    const records = await Promise.all(selected.map(async (key) => ({
      userId: key.name.slice(WATCHLIST_PREFIX.length),
      watchlist: await readWatchlist(env, key.name.slice(WATCHLIST_PREFIX.length)),
    })));
    watchers.push(...records.filter((record) => record.watchlist.items.length));
    pages += 1;
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor && pages < 5 && scanned < 500);
  return watchers;
}

async function processWatchEvents(payload, env) {
  if (!env.WATCHLISTS) throw new Error("Watchlist storage is not configured.");
  if (!env.DISCORD_BOT_TOKEN) throw new Error("Discord bot token is not configured.");
  if (!Array.isArray(payload.events) || payload.events.length > MAX_WATCH_EVENTS_PER_REQUEST) {
    throw new Error("Expected an events array containing no more than " + MAX_WATCH_EVENTS_PER_REQUEST + " items.");
  }
  const allowedTypes = new Set([
    "new_listing", "restock", "listing_reappeared", "price_drop", "price_hike",
    "became_unavailable_or_notify", "listing_removed",
  ]);
  const events = payload.events.filter((event) =>
    event && allowedTypes.has(event.type) && event.product && typeof event.product === "object"
  );
  if (!events.length) return { sent: 0, skipped: 0, failed: 0, complete: true };

  const watchers = await listWatchers(env);
  let sent = 0;
  let skipped = 0;
  let failed = 0;
  let complete = true;

  eventLoop:
  for (const event of events) {
    const eventId = await sha256Hex(eventIdentity(event));
    for (const watcher of watchers) {
      const matched = watcher.watchlist.items.some((item) => watchMatches(item.query, event.product));
      if (!matched) continue;
      const deliveryKey = "delivered:" + eventId + ":" + watcher.userId;
      if (await env.WATCHLISTS.get(deliveryKey)) {
        skipped += 1;
        continue;
      }
      if (sent >= MAX_WATCH_DMS_PER_REQUEST) {
        complete = false;
        break eventLoop;
      }
      try {
        await createAndSendWatchDm(watcher.userId, event, env);
        await env.WATCHLISTS.put(deliveryKey, "1", { expirationTtl: 60 * 60 * 24 * 45 });
        sent += 1;
      } catch (error) {
        failed += 1;
        console.warn("A personal watchlist DM could not be delivered:", String(error.message || error));
      }
    }
  }
  return { sent, skipped, failed, complete };
}

async function handleWatchEventsRequest(request, env) {
  if (!env.WATCH_EVENTS_TOKEN) return json({ error: "Watch event authentication is not configured." }, 503);
  const authorization = request.headers.get("Authorization") || "";
  if (!constantTimeEqual(authorization, "Bearer " + env.WATCH_EVENTS_TOKEN)) {
    return json({ error: "Unauthorized" }, 401);
  }
  const declaredLength = Number(request.headers.get("Content-Length") || 0);
  if (declaredLength > 64 * 1024) return json({ error: "Request body is too large." }, 413);
  const rawBody = await request.text();
  if (new TextEncoder().encode(rawBody).length > 64 * 1024) {
    return json({ error: "Request body is too large." }, 413);
  }
  let payload;
  try {
    payload = JSON.parse(rawBody);
  } catch {
    return json({ error: "Invalid JSON" }, 400);
  }
  try {
    const result = await processWatchEvents(payload, env);
    return json(result);
  } catch (error) {
    console.error("Watch event processing failed:", String(error.message || error));
    return json({ error: String(error.message || error).slice(0, 250) }, 503);
  }
}

async function handleInteraction(interaction, env, ctx) {
  if (interaction.type === 1) return json({ type: 1 });
  if (interaction.type === 4) {
    try {
      const choices = await autocompleteWatchModel(interaction, env);
      return json({ type: 8, data: { choices } });
    } catch (error) {
      console.warn("Discord model autocomplete failed:", String(error.message || error));
      return json({ type: 8, data: { choices: [] } });
    }
  }
  if (interaction.type !== 2) {
    return json({ type: 4, data: { content: "Unsupported interaction." } });
  }

  const command = interaction.data?.name;
  if (command === "help") {
    return json({
      type: 4,
      data: {
        embeds: [helpCommandEmbed()],
        components: [{
          type: 1,
          components: [{
            type: 2,
            style: 5,
            label: "View dashboard",
            url: DASHBOARD_URL,
          }],
        }],
        flags: 64,
      },
    });
  }
  if (command === "watch" || command === "unwatch" || command === "watchlist") {
    ctx.waitUntil((async () => {
      let message;
      try {
        message = await runWatchCommand(command, interaction, env);
      } catch (error) {
        console.error("Watchlist command failed:", String(error.message || error));
        message = "Watchlist request failed: " + String(error.message || error).slice(0, 200);
      }
      await sendInteractionFollowup(env.DISCORD_APPLICATION_ID, interaction.token, message);
    })());
    return json({ type: 5, data: { flags: 64 } });
  }

  const permissions = BigInt(interaction.member?.permissions || "0");
  if ((permissions & 8n) !== 8n) {
    return json({
      type: 4,
      data: {
        content: "Only server administrators can use /check and /trackerstatus.",
        flags: 64,
      },
    });
  }
  if (command !== "check" && command !== "trackerstatus") {
    return json({ type: 4, data: { content: "Unknown command.", flags: 64 } });
  }

  ctx.waitUntil((async () => {
    let message;
    try {
      if (command === "check") {
        const result = await dispatchIfIdle(env);
        if (result.dispatched) message = "ASUS outlet check dispatched successfully.";
        else {
          message = "A tracker run is already " + result.active.status + ".";
          if (result.active.html_url) message += "\n" + result.active.html_url;
        }
      } else {
        const runs = await recentRuns(env);
        if (!runs.length) message = "No tracker workflow runs were found.";
        else {
          const run = runs[0];
          message = "Latest tracker run: **" + run.status +
            (run.conclusion ? " • " + run.conclusion : "") + "**";
          if (run.created_at) message += "\nStarted: " + run.created_at;
          if (run.html_url) message += "\n" + run.html_url;
        }
      }
    } catch (error) {
      console.error("Interaction failed:", error);
      message = "Tracker request failed: " + String(error.message || error).slice(0, 250);
    }
    await sendInteractionFollowup(env.DISCORD_APPLICATION_ID, interaction.token, message);
  })());
  return json({ type: 5, data: { flags: 64 } });
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);

    if (request.method === "GET" && url.pathname === "/health") {
      const checks = {
        github_scheduler: Boolean(env.GITHUB_TOKEN),
        outlet_change_monitor: Boolean(env.WATCHLISTS),
        discord_interactions: Boolean(env.DISCORD_PUBLIC_KEY && env.DISCORD_APPLICATION_ID),
        watchlist_storage: Boolean(env.WATCHLISTS),
        watch_dm: Boolean(env.DISCORD_BOT_TOKEN),
        watch_event_auth: Boolean(env.WATCH_EVENTS_TOKEN),
        discord_message_cleanup: Boolean(env.DISCORD_BOT_TOKEN && env.WATCHLISTS && env.WATCH_EVENTS_TOKEN),
      };
      return json({
        ok: true,
        ready: Object.values(checks).every(Boolean),
        service: "asus-outlet-tracker-scheduler",
        features: { model_autocomplete: "catalogue-cache-v1", unwatch_autocomplete: "saved-only-v1", model_category_filter: "category-first-v1", legacy_card_cleanup: "one-time-global-product-card-reconciliation-v7" },
        checks,
      });
    }

    if (request.method === "POST" && url.pathname === "/watch-events") {
      return handleWatchEventsRequest(request, env);
    }
    if (request.method === "POST" && url.pathname === "/cleanup-legacy-events") {
      return handleLegacyEventCleanupRequest(request, env);
    }
    if (request.method !== "POST" || url.pathname !== "/discord") {
      return json({ error: "Not found" }, 404);
    }

    const rawBody = await request.text();
    const valid = await verifyDiscordRequest(
      request,
      rawBody,
      env.DISCORD_PUBLIC_KEY,
    );
    if (!valid) {
      return json({ error: "Invalid request signature" }, 401);
    }

    let interaction;
    try {
      interaction = JSON.parse(rawBody);
    } catch {
      return json({ error: "Invalid JSON" }, 400);
    }

    return handleInteraction(interaction, env, ctx);
  },

  async scheduled(controller, env, ctx) {
    ctx.waitUntil((async () => {
      try {
        const products = await refreshOutletCatalogue(env);
        console.log("ASUS autocomplete catalogue refreshed:", products.length, "models");
      } catch (error) {
        console.warn("ASUS autocomplete catalogue refresh failed:", String(error.message || error));
      }
      try {
        const result = await monitorOutletChanges(env);
        console.log("ASUS outlet monitor:", JSON.stringify(result));
      } catch (error) {
        console.error("ASUS outlet change monitor failed:", error);
        throw error;
      }
    })());
  },
};
