import test from "node:test";
import assert from "node:assert/strict";

const source = await import("../src/index.js");

test("health endpoint returns service status", async () => {
  const response = await source.default.fetch(
    new Request("https://example.workers.dev/health"),
    {},
    {},
  );
  assert.equal(response.status, 200);
  const health = await response.json();
  assert.equal(health.ok, true);
  assert.equal(health.ready, false);
  assert.deepEqual(health.checks, {
    github_scheduler: false,
    outlet_change_monitor: false,
    discord_interactions: false,
    watchlist_storage: false,
    watch_dm: false,
    watch_event_auth: false,
    discord_message_cleanup: false,
  });
});

test("health endpoint reports configured components without exposing secret values", async () => {
  const response = await source.default.fetch(
    new Request("https://example.workers.dev/health"),
    {
      GITHUB_TOKEN: "private-github-token",
      DISCORD_PUBLIC_KEY: "private-discord-key",
      DISCORD_APPLICATION_ID: "private-application-id",
      WATCHLISTS: {},
      DISCORD_BOT_TOKEN: "private-bot-token",
      WATCH_EVENTS_TOKEN: "private-watch-token",
    },
    {},
  );
  const body = await response.text();
  const health = JSON.parse(body);
  assert.equal(health.ready, true);
  assert.ok(Object.values(health.checks).every(Boolean));
  assert.equal(body.includes("private-"), false);
});


test("scheduled monitor dispatches only when the ASUS outlet page changes", async () => {
  const kv = new MemoryKV();
  const env = { WATCHLISTS: kv, GITHUB_TOKEN: "private-github-token" };
  const originalFetch = globalThis.fetch;
  let currentPrice = "₹97,993";
  let dispatchCount = 0;

  const outletPage = () => {
    const filler = "Refurbished laptop product information ".repeat(45);
    return new Response(
      "<html><body><h1>Refurbished Devices</h1>" +
      "<p>ASUS TUF Gaming F16 FX608JHR-RV135WS</p>" +
      "<p>Part Number: 90NR0NA1-M00790-RF</p>" +
      "<p>" + currentPrice + "</p><p>Notify me</p>" +
      filler + "</body></html>",
      { status: 200 },
    );
  };

  const catalogueHistory = {
    products: {
      "90NR0NA1-M00790-RF": {
        name: "ASUS TUF Gaming F16 FX608JHR-RV135WS (Refurbished Laptop)",
        part_number: "90NR0NA1-M00790-RF",
        category: "tuf",
        availability: "available",
        price_inr: 97993,
        missing_from_outlet: false,
        description: "Refurbished TUF gaming laptop",
      },
    },
  };
  globalThis.fetch = async (url, options = {}) => {
    const target = String(url);
    if (target.startsWith("https://www.asus.com/in/deals/outlet/")) {
      return outletPage();
    }
    if (target.includes("/contents/data/history.json?ref=main")) {
      return new Response(JSON.stringify({
        encoding: "base64",
        content: Buffer.from(JSON.stringify(catalogueHistory)).toString("base64"),
      }), { status: 200 });
    }
    if (target.includes("/actions/workflows/test-scraper.yml/runs?")) {
      return new Response(JSON.stringify({ workflow_runs: [] }), { status: 200 });
    }
    if (target.endsWith("/actions/workflows/test-scraper.yml/dispatches")) {
      dispatchCount += 1;
      assert.equal(options.method, "POST");
      return new Response(null, { status: 204 });
    }
    throw new Error("Unexpected fetch: " + target);
  };

  const runPoll = async () => {
    const ctx = { waitUntil(promise) { this.pending = promise; } };
    await source.default.scheduled({}, env, ctx);
    await ctx.pending;
  };

  try {
    await runPoll(); // first poll establishes the baseline, caches models and performs one sync
    assert.equal(dispatchCount, 1);
    const cachedCatalogue = await kv.get("catalogue:asus-outlet:v1", "json");
    assert.equal(cachedCatalogue.products[0].part_number, "90NR0NA1-M00790-RF");

    await runPoll(); // unchanged outlet: no workflow run
    assert.equal(dispatchCount, 1);

    currentPrice = "₹92,993"; // real price change on the page
    await runPoll();
    assert.equal(dispatchCount, 2);

    await runPoll(); // same changed page: still no duplicate run
    assert.equal(dispatchCount, 2);
  } finally {
    globalThis.fetch = originalFetch;
  }
});


test("legacy Discord cleanup preserves canonical product cards and deletes prior copies", async () => {
  const kv = new MemoryKV();
  const env = {
    WATCHLISTS: kv,
    WATCH_EVENTS_TOKEN: "migration-secret",
    DISCORD_BOT_TOKEN: "private-bot-token",
  };
  const originalFetch = globalThis.fetch;
  const deleted = [];
  let historyFetches = 0;
  globalThis.fetch = async (url, options = {}) => {
    const target = String(url);
    if (target.includes("/webhooks/123456789012345678/webhook-token")) {
      return new Response(JSON.stringify({ id: "123456789012345678", channel_id: "234567890123456789" }), { status: 200 });
    }
    if (target === "https://discord.com/api/v10/channels/234567890123456789") {
      return new Response(JSON.stringify({ id: "234567890123456789", name: "vivobook" }), { status: 200 });
    }
    if (target.includes("/channels/234567890123456789/messages?limit=100")) {
      historyFetches += 1;
      return new Response(JSON.stringify([
        {
          id: "300000000000000001",
          webhook_id: "123456789012345678",
          timestamp: new Date().toISOString(),
          embeds: [{ title: "📉 Price Drop" }],
        },
        {
          id: "300000000000000002",
          webhook_id: "123456789012345678",
          timestamp: new Date().toISOString(),
          embeds: [{ title: "ASUS Vivobook product card" }],
        },
        {
          id: "300000000000000003",
          webhook_id: "999999999999999999",
          timestamp: new Date().toISOString(),
          embeds: [{ title: "📉 Price Drop" }],
        },
        {
          id: "300000000000000004",
          webhook_id: "888888888888888888",
          timestamp: new Date().toISOString(),
          embeds: [{
            title: "🟢 Product Available",
            description: "**ASUS Vivobook test**",
            fields: [{ name: "🔖 Product code", value: "90NB-TEST-RF" }],
            footer: { text: "ASUS India • Refurbished Outlet Tracker" },
          }],
        },
        {
          id: "300000000000000005",
          webhook_id: "123456789012345678",
          timestamp: new Date().toISOString(),
          embeds: [{
            title: "🟢 Product Available",
            fields: [{ name: "🔖 Product code", value: "90NB-OTHER-RF" }],
          }],
        },
        {
          id: "300000000000000006",
          webhook_id: "777777777777777777",
          timestamp: new Date().toISOString(),
          embeds: [{
            title: "🟢 Product Available",
            description: "**ASUS Vivobook test**\\nProduct code: 90NB-TEST-RF",
            footer: { text: "ASUS India • Refurbished Outlet Tracker" },
          }],
        },
        {
          id: "300000000000000007",
          author: { username: "Nakime", bot: true },
          timestamp: new Date().toISOString(),
          embeds: [{
            title: "📉 Price Drop",
            fields: [{ name: "Product Code", value: "90NB-TEST-RF" }],
          }],
        },
      ]), { status: 200 });
    }
    if (target.endsWith("/channels/234567890123456789/messages/bulk-delete")) {
      assert.equal(options.method, "POST");
      const ids = JSON.parse(options.body).messages;
      assert.deepEqual(ids.sort(), [
        "300000000000000001",
        "300000000000000004",
        "300000000000000006",
        "300000000000000007",
      ]);
      deleted.push(...ids.map((id) =>
        "https://discord.com/api/v10/channels/234567890123456789/messages/" + id
      ));
      return new Response(null, { status: 204 });
    }
    if (
      target.endsWith("/channels/234567890123456789/messages/300000000000000001") ||
      target.endsWith("/channels/234567890123456789/messages/300000000000000004") ||
      target.endsWith("/channels/234567890123456789/messages/300000000000000006")
    ) {
      assert.equal(options.method, "DELETE");
      deleted.push(target);
      return new Response(null, { status: 204 });
    }
    throw new Error("Unexpected fetch: " + target);
  };

  try {
    const unauthorized = await source.default.fetch(
      new Request("https://example.workers.dev/cleanup-legacy-events", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ webhooks: { vivobook: "https://discord.com/api/webhooks/123456789012345678/webhook-token" } }),
      }),
      env,
      {},
    );
    assert.equal(unauthorized.status, 401);

    const response = await source.default.fetch(
      new Request("https://example.workers.dev/cleanup-legacy-events", {
        method: "POST",
        headers: { Authorization: "Bearer migration-secret", "content-type": "application/json" },
        body: JSON.stringify({
          webhooks: { vivobook: "https://discord.com/api/webhooks/123456789012345678/webhook-token" },
          canonical_product_cards: { "90NB-TEST-RF": "300000000000000002" },
        }),
      }),
      env,
      {},
    );
    assert.equal(response.status, 200);
    const result = await response.json();
    assert.equal(result.complete, true);
    assert.equal(result.deleted, 4);
    assert.equal(result.duplicate_cards_deleted, 3);
    assert.equal(result.total_duplicate_cards_deleted, 3);
    assert.equal(result.scanned, 7);
    assert.equal(deleted.length, 4);
    assert.ok(deleted.some((url) => url.endsWith("/300000000000000001")));
    assert.ok(deleted.some((url) => url.endsWith("/300000000000000004")));
    assert.ok(deleted.some((url) => url.endsWith("/300000000000000006")));
    assert.ok(deleted.some((url) => url.endsWith("/300000000000000007")));
    assert.ok(!deleted.some((url) => url.endsWith("/300000000000000002")));
    assert.equal(historyFetches, 1);

    const secondResponse = await source.default.fetch(
      new Request("https://example.workers.dev/cleanup-legacy-events", {
        method: "POST",
        headers: { Authorization: "Bearer migration-secret", "content-type": "application/json" },
        body: JSON.stringify({
          webhooks: { vivobook: "https://discord.com/api/webhooks/123456789012345678/webhook-token" },
          canonical_product_cards: { "90NB-TEST-RF": "300000000000000002" },
        }),
      }),
      env,
      {},
    );
    const secondResult = await secondResponse.json();
    assert.equal(secondResult.already_complete, true);
    assert.equal(deleted.length, 4);
    assert.equal(historyFetches, 1);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("legacy event-channel cleanup removes app-authored alerts but preserves category cards", async () => {
  const kv = new MemoryKV();
  const env = {
    WATCHLISTS: kv,
    WATCH_EVENTS_TOKEN: "migration-secret",
    DISCORD_BOT_TOKEN: "private-bot-token",
  };
  const originalFetch = globalThis.fetch;
  const deleted = [];
  globalThis.__cleanupRateLimitUsed = false;
  globalThis.fetch = async (url, options = {}) => {
    const target = String(url);
    if (target.includes("/webhooks/111111111111111111/price-drop-hook")) {
      return new Response(JSON.stringify({ id: "111111111111111111", channel_id: "222222222222222222" }), { status: 200 });
    }
    if (target.includes("/webhooks/333333333333333333/tuf-hook")) {
      return new Response(JSON.stringify({ id: "333333333333333333", channel_id: "444444444444444444" }), { status: 200 });
    }
    if (target === "https://discord.com/api/v10/channels/222222222222222222") {
      return new Response(JSON.stringify({ id: "222222222222222222", name: "price-drops" }), { status: 200 });
    }
    if (target === "https://discord.com/api/v10/channels/444444444444444444") {
      return new Response(JSON.stringify({ id: "444444444444444444", name: "tuf" }), { status: 200 });
    }
    if (target.includes("/channels/222222222222222222/messages?limit=100") && !globalThis.__cleanupRateLimitUsed) {
      globalThis.__cleanupRateLimitUsed = true;
      return new Response(JSON.stringify({ message: "rate limited", retry_after: 0.001 }), { status: 429, headers: { "Retry-After": "0.001" } });
    }
    if (target.includes("/channels/222222222222222222/messages?limit=100")) {
      return new Response(JSON.stringify([
        {
          id: "555555555555555551",
          timestamp: new Date().toISOString(),
          author: { username: "Nakime", bot: true },
          embeds: [],
          components: [{ type: 1, components: [] }],
        },
        {
          id: "555555555555555552",
          timestamp: new Date().toISOString(),
          author: { username: "Human Moderator", bot: false },
          embeds: [{ title: "Server Notice" }],
        },
      ]), { status: 200 });
    }
    if (target.includes("/channels/444444444444444444/messages?limit=100")) {
      return new Response(JSON.stringify([
        {
          id: "666666666666666661",
          timestamp: new Date().toISOString(),
          author: { username: "Nakime", bot: true },
          embeds: [{ title: "📉 Price Drop" }],
        },
        {
          id: "666666666666666662",
          timestamp: new Date().toISOString(),
          webhook_id: "333333333333333333",
          embeds: [{
            title: "❌ Product Temporarily Unavailable",
            fields: [{ name: "🔖 Product code", value: "90NR-LIVE-RF" }],
            footer: { text: "ASUS India • Refurbished Outlet Tracker" },
          }],
        },
      ]), { status: 200 });
    }
    if (target.endsWith("/channels/222222222222222222/messages/555555555555555551")) {
      assert.equal(options.method, "DELETE");
      deleted.push(target);
      return new Response(null, { status: 204 });
    }
    throw new Error("Unexpected fetch: " + target);
  };

  try {
    const response = await source.default.fetch(
      new Request("https://example.workers.dev/cleanup-legacy-events", {
        method: "POST",
        headers: { Authorization: "Bearer migration-secret", "content-type": "application/json" },
        body: JSON.stringify({
          webhooks: {
            price_drops: "https://discord.com/api/webhooks/111111111111111111/price-drop-hook",
            tuf: "https://discord.com/api/webhooks/333333333333333333/tuf-hook",
          },
          canonical_product_cards: { "90NR-LIVE-RF": "666666666666666662" },
        }),
      }),
      env,
      {},
    );
    assert.equal(response.status, 200);
    const result = await response.json();
    assert.equal(result.complete, true);
    assert.equal(result.deleted, 1);
    assert.equal(result.scanned, 4);
    const eventChannel = result.channels.find((channel) => channel.webhook_names.includes("price_drops"));
    assert.equal(eventChannel.channel_name, "price-drops");
    assert.equal(eventChannel.legacy_event_messages_matched, 1);
    assert.deepEqual(eventChannel.legacy_event_titles_seen, ["Server Notice"]);
    assert.deepEqual(deleted, [
      "https://discord.com/api/v10/channels/222222222222222222/messages/555555555555555551",
    ]);
    const saved = await kv.get("migration:legacy-discord-cards:v7", "json");
    assert.equal(saved?.completed, true);
    assert.equal(saved?.channels?.["222222222222222222"]?.legacy_event_channel, true);
    assert.equal(saved?.channels?.["444444444444444444"]?.legacy_event_channel, false);
  } finally {
    globalThis.fetch = originalFetch;
    delete globalThis.__cleanupRateLimitUsed;
  }
});

test("legacy Discord cleanup remains pending when the bot cannot read or manage channel messages", async () => {
  const kv = new MemoryKV();
  const env = {
    WATCHLISTS: kv,
    WATCH_EVENTS_TOKEN: "migration-secret",
    DISCORD_BOT_TOKEN: "private-bot-token",
  };
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url) => {
    const target = String(url);
    if (target.includes("/webhooks/123456789012345678/webhook-token")) {
      return new Response(JSON.stringify({ id: "123456789012345678", channel_id: "234567890123456789" }), { status: 200 });
    }
    if (target === "https://discord.com/api/v10/channels/234567890123456789") {
      return new Response(JSON.stringify({ id: "234567890123456789", name: "vivobook" }), { status: 200 });
    }
    if (target.includes("/channels/234567890123456789/messages?limit=100")) {
      return new Response(JSON.stringify({ message: "Missing Permissions", code: 50013 }), { status: 403 });
    }
    throw new Error("Unexpected fetch: " + target);
  };

  try {
    const response = await source.default.fetch(
      new Request("https://example.workers.dev/cleanup-legacy-events", {
        method: "POST",
        headers: { Authorization: "Bearer migration-secret", "content-type": "application/json" },
        body: JSON.stringify({ webhooks: { vivobook: "https://discord.com/api/webhooks/123456789012345678/webhook-token" } }),
      }),
      env,
      {},
    );
    assert.equal(response.status, 503);
    const result = await response.json();
    assert.match(result.error, /View Channel, Read Message History, and Manage Messages/);
    const saved = await kv.get("migration:legacy-discord-cards:v7", "json");
    assert.notEqual(saved?.completed, true);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("unknown routes return 404", async () => {
  const response = await source.default.fetch(
    new Request("https://example.workers.dev/not-found"),
    {},
    {},
  );
  assert.equal(response.status, 404);
});

test("Discord endpoint rejects missing signatures", async () => {
  const response = await source.default.fetch(
    new Request("https://example.workers.dev/discord", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ type: 1 }),
    }),
    { DISCORD_PUBLIC_KEY: "0".repeat(64) },
    {},
  );
  assert.equal(response.status, 401);
});


import { generateKeyPairSync, sign } from "node:crypto";

class MemoryKV {
  constructor() { this.values = new Map(); }
  async get(key, type) {
    const value = this.values.get(key);
    if (value === undefined) return null;
    return type === "json" ? JSON.parse(value) : value;
  }
  async put(key, value) { this.values.set(key, value); }
  async delete(key) { this.values.delete(key); }
  async list({ prefix = "", limit = 1000 } = {}) {
    const keys = [...this.values.keys()]
      .filter((key) => key.startsWith(prefix))
      .sort()
      .slice(0, limit)
      .map((name) => ({ name }));
    return { keys, list_complete: true };
  }
}

const keyPair = generateKeyPairSync("ed25519");
const publicKeyHex = keyPair.publicKey.export({ type: "spki", format: "der" }).subarray(-32).toString("hex");

async function discordInteractionRequest(interaction) {
  const body = JSON.stringify(interaction);
  const timestamp = Math.floor(Date.now() / 1000).toString();
  const signature = sign(null, Buffer.from(timestamp + body), keyPair.privateKey).toString("hex");
  return new Request("https://example.workers.dev/discord", {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "X-Signature-Timestamp": timestamp,
      "X-Signature-Ed25519": signature,
    },
    body,
  });
}

test("help command is available to non-admin members and replies privately with a dashboard button", async () => {
  const env = {
    DISCORD_PUBLIC_KEY: publicKeyHex,
    DISCORD_APPLICATION_ID: "app-id",
  };
  const interaction = {
    type: 2,
    guild_id: "guild-1",
    member: { permissions: "0", user: { id: "user-1" } },
    token: "interaction-token",
    application_id: "app-id",
    data: { name: "help" },
  };
  const response = await source.default.fetch(
    await discordInteractionRequest(interaction),
    env,
    {},
  );
  assert.equal(response.status, 200);
  const result = await response.json();
  assert.equal(result.type, 4);
  assert.equal(result.data.flags, 64);
  assert.equal(result.data.content, undefined);
  assert.equal(result.data.embeds.length, 1);
  const help = result.data.embeds[0];
  assert.equal(help.title, "Nakime • Help Centre");
  assert.equal(help.color, 0x5865f2);
  assert.match(help.description, /ASUS India refurbished listings/i);
  assert.deepEqual(help.fields.filter((field) => field.name !== "\u200b").map((field) => field.name), [
    "PERSONAL WATCHLIST",
    "LIVE PRODUCT CARDS",
    "ADMIN TOOLS",
    "NOTIFICATIONS",
  ]);
  assert.equal(help.fields.filter((field) => field.name === "\u200b").length, 3);
  assert.ok(help.fields.every((field) => field.inline === false));
  const helpText = help.fields.map((field) => field.value).join("\n");
  assert.ok(helpText.includes("/watch"));
  assert.ok(helpText.includes("/watchlist"));
  assert.ok(helpText.includes("/unwatch"));
  assert.ok(helpText.includes("/check"));
  assert.ok(helpText.includes("/trackerstatus"));
  assert.match(helpText, /20 models/i);
  assert.match(helpText, /#vivobook/);
  assert.match(helpText, /DM/);
  assert.equal(help.footer.text, "ASUS India Outlet Tracker • Nakime");
  assert.equal(result.data.components.length, 1);
  assert.equal(result.data.components[0].type, 1);
  assert.equal(result.data.components[0].components.length, 1);
  assert.deepEqual(result.data.components[0].components[0], {
    type: 2,
    style: 5,
    label: "View dashboard",
    url: "https://magnetichydra.github.io/asus-outlet-tracker/",
  });
});

test("watch, watchlist and unwatch are private and scoped by Discord user", async () => {
  const kv = new MemoryKV();
  const env = {
    WATCHLISTS: kv,
    DISCORD_PUBLIC_KEY: publicKeyHex,
    DISCORD_APPLICATION_ID: "app-id",
  };
  const originalFetch = globalThis.fetch;
  const followups = [];
  globalThis.fetch = async (url, options) => {
    if (String(url).includes("/webhooks/")) {
      followups.push(JSON.parse(options.body));
      return new Response("{}", { status: 200 });
    }
    throw new Error("Unexpected fetch: " + url);
  };
  const ctx = { waitUntil(promise) { this.pending = promise; } };
  try {
    const base = {
      type: 2,
      guild_id: "guild-1",
      member: { permissions: "0", user: { id: "user-1" } },
      token: "interaction-token",
      application_id: "app-id",
    };
    let response = await source.default.fetch(
      await discordInteractionRequest({
        ...base,
        data: { name: "watch", options: [
          { name: "category", type: 3, value: "tuf" },
          { name: "model", type: 3, value: "TUF Gaming F16" },
        ] },
      }),
      env,
      ctx,
    );
    assert.equal(response.status, 200);
    assert.equal((await response.json()).data.flags, 64);
    await ctx.pending;
    assert.match(followups.at(-1).content, /Added/);

    response = await source.default.fetch(
      await discordInteractionRequest({ ...base, data: { name: "watchlist" } }),
      env,
      ctx,
    );
    assert.equal(response.status, 200);
    await ctx.pending;
    assert.match(followups.at(-1).content, /TUF Gaming F16/);
    const savedItems = (await kv.get("watchlist:user-1", "json")).items;
    assert.deepEqual(savedItems.map((item) => item.query), ["TUF Gaming F16"]);
    assert.equal(savedItems[0].category, "tuf");

    const otherUser = { ...base, member: { permissions: "0", user: { id: "user-2" } } };
    response = await source.default.fetch(
      await discordInteractionRequest({ ...otherUser, data: { name: "watchlist" } }),
      env,
      ctx,
    );
    await ctx.pending;
    assert.match(followups.at(-1).content, /empty/);

    response = await source.default.fetch(
      await discordInteractionRequest({
        ...base,
        data: { name: "unwatch", options: [
          { name: "category", type: 3, value: "tuf" },
          { name: "model", type: 3, value: "tuf gaming f16" },
        ] },
      }),
      env,
      ctx,
    );
    await ctx.pending;
    assert.match(followups.at(-1).content, /Removed/);
    assert.equal(await kv.get("watchlist:user-1", "json"), null);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("watch event endpoint sends a matching DM once and rejects bad tokens", async () => {
  const kv = new MemoryKV();
  await kv.put("watchlist:user-7", JSON.stringify({
    items: [{ query: "Vivobook S 16" }],
  }));
  const env = {
    WATCHLISTS: kv,
    WATCH_EVENTS_TOKEN: "shared-secret",
    DISCORD_BOT_TOKEN: "bot-secret",
  };
  const event = {
    type: "price_drop",
    product_key: "90NB-TEST-RF",
    checked_at: "2026-12-24T12:00:00+00:00",
    old_price_inr: 60000,
    new_price_inr: 55000,
    product: {
      name: "ASUS Vivobook S 16",
      part_number: "90NB-TEST-RF",
      price_inr: 55000,
      url: "https://www.asus.com/in/example",
    },
  };
  const body = JSON.stringify({ events: [event] });
  const bad = await source.default.fetch(new Request("https://example.workers.dev/watch-events", {
    method: "POST", headers: { Authorization: "Bearer wrong" }, body,
  }), env, {});
  assert.equal(bad.status, 401);

  const originalFetch = globalThis.fetch;
  const sentMessages = [];
  globalThis.fetch = async (url, options) => {
    if (String(url).endsWith("/users/@me/channels")) {
      return new Response(JSON.stringify({ id: "dm-1" }), { status: 200 });
    }
    if (String(url).endsWith("/channels/dm-1/messages")) {
      sentMessages.push(JSON.parse(options.body));
      return new Response("{}", { status: 200 });
    }
    throw new Error("Unexpected fetch: " + url);
  };
  try {
    const request = () => new Request("https://example.workers.dev/watch-events", {
      method: "POST",
      headers: { Authorization: "Bearer shared-secret", "content-type": "application/json" },
      body,
    });
    let response = await source.default.fetch(request(), env, {});
    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), { sent: 1, skipped: 0, failed: 0, complete: true });
    assert.equal(sentMessages.length, 1);
    assert.equal(sentMessages[0].embeds[0].title, "📉 Price dropped");
    assert.equal(sentMessages[0].allowed_mentions.parse.length, 0);

    response = await source.default.fetch(request(), env, {});
    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), { sent: 0, skipped: 1, failed: 0, complete: true });
    assert.equal(sentMessages.length, 1);
  } finally {
    globalThis.fetch = originalFetch;
  }
});


test("Discord watch autocomplete reads the warm catalogue cache and keeps custom text", async () => {
  const kv = new MemoryKV();
  await kv.put("catalogue:asus-outlet:v1", JSON.stringify({
    cached_at: Date.now(),
    products: [
      {
        name: "ASUS TUF Gaming F16 FX608JHR-RV135WS",
        part_number: "90NR0NA1-M00790-RF",
        category: "tuf",
        availability: "available",
        price_inr: 97993,
        description: "Refurbished TUF gaming laptop",
      },
      {
        name: "ASUS Zenbook 14 UX3405",
        part_number: "90NB-ZENBOOK-RF",
        category: "zenbook",
        availability: "available",
        price_inr: 89993,
        description: "Refurbished Zenbook laptop",
      },
    ],
  }));
  const env = {
    WATCHLISTS: kv,
    GITHUB_TOKEN: "private-github-token",
    DISCORD_PUBLIC_KEY: publicKeyHex,
  };
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => {
    throw new Error("Autocomplete must not make an external network request.");
  };

  try {
    const response = await source.default.fetch(
      await discordInteractionRequest({
        type: 4,
        guild_id: "guild-1",
        member: { user: { id: "user-1" } },
        data: {
          name: "watch",
          options: [
            { name: "category", type: 3, value: "tuf" },
            { name: "model", type: 3, value: "TUF", focused: true },
          ],
        },
      }),
      env,
      {},
    );
    assert.equal(response.status, 200);
    const body = await response.json();
    assert.equal(body.type, 8);
    assert.ok(body.data.choices.some((choice) => choice.value === "90NR0NA1-M00790-RF"));
    assert.ok(!body.data.choices.some((choice) => choice.value === "90NB-ZENBOOK-RF"));
    assert.ok(body.data.choices.some((choice) => choice.name.startsWith("Use custom text: TUF")));
    assert.ok(body.data.choices.length <= 25);

    await kv.put("watchlist:user-1", JSON.stringify({
      items: [
        { query: "90NR0NA1-M00790-RF" },
        { query: "Saved Zenbook", category: "zenbook" },
      ],
    }));
    const unwatchResponse = await source.default.fetch(
      await discordInteractionRequest({
        type: 4,
        guild_id: "guild-1",
        member: { user: { id: "user-1" } },
        data: {
          name: "unwatch",
          options: [
            { name: "category", type: 3, value: "tuf" },
            { name: "model", type: 3, value: "90NR", focused: true },
          ],
        },
      }),
      env,
      {},
    );
    const unwatchBody = await unwatchResponse.json();
    assert.equal(unwatchBody.type, 8);
    assert.deepEqual(unwatchBody.data.choices, [
      { name: "Saved: 90NR0NA1-M00790-RF", value: "90NR0NA1-M00790-RF" },
    ]);

    const zenbookUnwatchResponse = await source.default.fetch(
      await discordInteractionRequest({
        type: 4,
        guild_id: "guild-1",
        member: { user: { id: "user-1" } },
        data: {
          name: "unwatch",
          options: [
            { name: "category", type: 3, value: "zenbook" },
            { name: "model", type: 3, value: "saved", focused: true },
          ],
        },
      }),
      env,
      {},
    );
    const zenbookUnwatchBody = await zenbookUnwatchResponse.json();
    assert.equal(zenbookUnwatchBody.type, 8);
    assert.deepEqual(zenbookUnwatchBody.data.choices, [
      { name: "Saved: Saved Zenbook", value: "Saved Zenbook" },
    ]);

    const unsavedUnwatchResponse = await source.default.fetch(
      await discordInteractionRequest({
        type: 4,
        guild_id: "guild-1",
        member: { user: { id: "user-1" } },
        data: {
          name: "unwatch",
          options: [
            { name: "category", type: 3, value: "tuf" },
            { name: "model", type: 3, value: "not-saved", focused: true },
          ],
        },
      }),
      env,
      {},
    );
    const unsavedUnwatchBody = await unsavedUnwatchResponse.json();
    assert.equal(unsavedUnwatchBody.type, 8);
    assert.deepEqual(unsavedUnwatchBody.data.choices, []);
  } finally {
    globalThis.fetch = originalFetch;
  }
});
