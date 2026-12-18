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
  assert.deepEqual(await response.json(), {
    ok: true,
    service: "asus-outlet-tracker-scheduler",
  });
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
