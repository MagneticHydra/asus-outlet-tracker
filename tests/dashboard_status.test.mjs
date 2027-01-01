import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const html = readFileSync(new URL("../docs/index.html", import.meta.url), "utf8");
const scripts = [...html.matchAll(/<script\\b[^>]*>([\\s\\S]*?)<\\/script>/gi)].map(match => match[1]);
assert.ok(scripts.length, "dashboard scripts should exist");
const script = scripts.find(source => source.includes("async function loadStatus()"));
assert.ok(script, "dashboard status script should exist");
const start = script.indexOf("function healthValue(");
const end = script.indexOf("\\nconst statusToggle", start);
assert.ok(start >= 0 && end > start, "status rendering block should exist");
const statusProgram = `
const dateLabel = value => value ? new Date(value).toISOString() : "Time unavailable";
let systemStatus = null;
` + script.slice(start, end) + "\\nthis.runStatus = loadStatus;";

function makeDashboard(status) {
  const elements = new Map();
  const document = {
    querySelector(selector) {
      if (!elements.has(selector)) {
        elements.set(selector, {
          textContent: "",
          href: "",
          hidden: true,
          dataset: {},
          classes: new Set(),
          classList: {
            remove(...names) {
              for (const name of names) elements.get(selector).classes.delete(name);
            },
            add(...names) {
              for (const name of names) elements.get(selector).classes.add(name);
            },
          },
        });
      }
      return elements.get(selector);
    },
  };
  const sandbox = {
    document,
    Date,
    Number,
    String,
    Math,
    STATUS_URL: "./data/system_status.json",
    fetch: async () => ({
      ok: true,
      json: async () => status,
    }),
  };
  vm.createContext(sandbox);
  vm.runInContext(statusProgram, sandbox);
  return { elements, run: () => sandbox.runStatus() };
}

test("fresh status renders scrape, catalogue, link and Discord summaries", async () => {
  const lastSuccess = new Date(Date.now() - 5 * 60 * 1000).toISOString();
  const dashboard = makeDashboard({
    generated_at: lastSuccess,
    workflow: {
      outcome: "success",
      scrape_outcome: "success",
      run_number: "47",
      run_url: "https://github.com/MagneticHydra/asus-outlet-tracker/actions/runs/12345",
    },
    scraper: {
      last_successful_at: lastSuccess,
      parsed_product_count: 24,
      tracked_product_count: 45,
      product_page_checks: {
        checked: 8,
        reachable: 5,
        unknown: 2,
        ghost_suspected: 1,
      },
    },
    catalogue: { available_priced_count: 18, archive_count: 27 },
    discord: {
      last_run_outcome: "success",
      last_attempt_at: lastSuccess,
      summary: {
        generated_at: lastSuccess,
        public_events: { status: "success", deliveries: 2, destinations_configured: 4 },
        personal_watchlists: { status: "success", configured: true, dm_deliveries: 3 },
        product_cards: { status: "success", created: 1, edited: 20 },
      },
    },
  });

  await dashboard.run();
  assert.equal(dashboard.elements.get("#healthScraper").textContent, "Fresh");
  assert.equal(dashboard.elements.get("#healthCatalogue").textContent, "18 available");
  assert.equal(dashboard.elements.get("#healthLinks").textContent, "1 suspected");
  assert.equal(dashboard.elements.get("#healthDiscord").textContent, "Operational");
  assert.match(dashboard.elements.get("#healthLinksMeta").textContent, /2 inconclusive/);
  assert.equal(
    dashboard.elements.get("#healthRunLink").href,
    "https://github.com/MagneticHydra/asus-outlet-tracker/actions/runs/12345",
  );
  assert.equal(dashboard.elements.get("#healthRunLink").hidden, false);
});

test("stale successful snapshots are visibly marked stale", async () => {
  const oldSuccess = new Date(Date.now() - 5 * 60 * 60 * 1000).toISOString();
  const dashboard = makeDashboard({
    generated_at: oldSuccess,
    workflow: { outcome: "success", scrape_outcome: "success" },
    scraper: { last_successful_at: oldSuccess },
    catalogue: { available_priced_count: 12, archive_count: 9 },
    discord: {},
  });

  await dashboard.run();
  assert.equal(dashboard.elements.get("#healthScraper").textContent, "Stale");
  assert.ok(dashboard.elements.get("#healthScraper").classes.has("health-bad"));
});

test("failed latest scrape is shown without dropping last successful catalogue counts", async () => {
  const lastGood = new Date(Date.now() - 10 * 60 * 1000).toISOString();
  const dashboard = makeDashboard({
    generated_at: new Date().toISOString(),
    workflow: { outcome: "failure", scrape_outcome: "failure", discord_outcome: "skipped" },
    scraper: {
      last_successful_at: lastGood,
      last_run_outcome: "failure",
      parsed_product_count: 20,
      tracked_product_count: 33,
    },
    catalogue: { available_priced_count: 16, archive_count: 17 },
    discord: {
      last_run_outcome: "failure",
      summary: { public_events: { status: "failed" } },
    },
  });

  await dashboard.run();
  assert.equal(dashboard.elements.get("#healthScraper").textContent, "Latest scrape failed");
  assert.equal(dashboard.elements.get("#healthCatalogue").textContent, "16 available");
  assert.equal(dashboard.elements.get("#healthDiscord").textContent, "Needs attention");
});
