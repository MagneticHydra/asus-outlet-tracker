import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const html = readFileSync(new URL("../docs/index.html", import.meta.url), "utf8");
const scripts = [...html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/gi)].map(match => match[1]);
const script = scripts.find(source => source.includes("function historyPointsInRange"));
assert.ok(script, "dashboard history helpers should exist");
const start = script.indexOf("const CORE_SPEC_KEYS=");
const end = script.indexOf("function bindMagneticControls", start);
assert.ok(start >= 0 && end > start, "specification and history helpers should be extractable");

const program = script.slice(start, end) + `
this.api = {
  specLabel, missingCoreSpecs, specCompletenessLabel, specSourceLabel, missingSpecValue,
  historyPointsInRange, historyWindowLabel, renderPriceHistory,
};
`;
const sandbox = {
  Date,
  Number,
  Math,
  String,
  Array,
  Set,
  Intl,
  fmt: value => "₹" + Number(value).toLocaleString("en-IN"),
  esc: value => String(value ?? "").replace(/[&<>"]/g, char => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;",
  }[char])),
  dateLabel: value => new Date(value).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }),
  detailChart: points => "<svg data-points=\"" + points.length + "\"></svg>",
  bindChart: () => {},
};
vm.createContext(sandbox);
vm.runInContext(program, sandbox);
const api = sandbox.api;

function historyPanel() {
  const buttons = ["1M", "3M", "1Y", "Overall"].map(range => ({
    dataset: { historyRange: range },
    attrs: {},
    setAttribute(name, value) { this.attrs[name] = value; },
  }));
  const nodes = {
    "#historyRangeWindow": { textContent: "" },
    "#historySummary": { textContent: "" },
    "#historyChart": { innerHTML: "" },
    "#priceChecksDisclosure": {
      hidden: true,
      querySelector() { return { textContent: "" }; },
    },
    "#priceChecksList": { innerHTML: "" },
  };
  return {
    nodes,
    buttons,
    querySelector(selector) { return nodes[selector]; },
    querySelectorAll(selector) { return selector === "[data-history-range]" ? buttons : []; },
  };
}

test("shared specification labels preserve required abbreviations", () => {
  assert.equal(api.specLabel("os"), "OS");
  assert.equal(api.specLabel("cpu"), "CPU");
  assert.equal(api.specLabel("gpu"), "GPU");
  assert.equal(api.specLabel("ram"), "RAM");
  assert.equal(api.specLabel("npu"), "NPU");
  assert.equal(api.specLabel("display"), "Display");
  assert.equal(api.specLabel("expansion_slots"), "Expansion slots");
  assert.equal(api.specLabel("wifi"), "Wi-Fi");
  assert.equal(api.specLabel("ports"), "I/O ports");
  assert.equal(api.specLabel("color_gamut"), "Color gamut");
  assert.equal(api.specLabel("mystery_feature"), "Mystery Feature");
});

test("missing core fields are explicit and provenance stays attached", () => {
  const product = {
    specs: { display: "FHD 60Hz" },
    spec_status: "partial",
    missing_core_specs: ["cpu", "gpu", "ram", "storage"],
    spec_source: {
      level: "verified_model_fallback",
      url: "https://www.asus.com/in/laptops/example/techspec/",
      label: "Exact ASUS source",
    },
  };
  assert.deepEqual(Array.from(api.missingCoreSpecs(product)), ["cpu", "gpu", "ram", "storage"]);
  assert.match(api.specCompletenessLabel(product), /Missing from feed: CPU, GPU, RAM, Storage/);
  assert.equal(api.specSourceLabel(product), "Exact ASUS source");
  assert.equal(api.missingSpecValue(product, "gpu"), "Not captured yet");
  assert.equal(api.missingSpecValue({
    ...product,
    spec_status: "unverified",
    spec_source: { level: "unverified", label: "No verified page" },
  }, "gpu"), "Needs verification");
});

test("Overall range is accurately labelled as the feed's available history", () => {
  const points = [
    { checked_at: "2026-12-01T00:00:00Z", price_inr: 50000 },
    { checked_at: "2027-01-01T00:00:00Z", price_inr: 49000 },
  ];
  assert.match(api.historyWindowLabel(points, "Overall", new Date("2027-01-02T00:00:00Z")), /All available tracker history/);
  assert.match(api.historyWindowLabel(points, "Overall", new Date("2027-01-02T00:00:00Z")), /up to 90 recent checks/);
});

test("1M, 3M and 1Y use timestamp cutoffs, not observation counts", () => {
  const now = new Date("2027-01-02T12:00:00Z");
  const points = [
    { checked_at: "2026-10-01T12:00:00Z", price_inr: 50000 },
    { checked_at: "2026-12-03T12:00:00Z", price_inr: 49000 },
    { checked_at: "2026-12-20T12:00:00Z", price_inr: 48000 },
    { checked_at: "2027-01-01T12:00:00Z", price_inr: 47000 },
    { checked_at: "2027-02-01T12:00:00Z", price_inr: 46000 },
    { checked_at: "invalid timestamp", price_inr: 45000 },
  ];
  assert.deepEqual(Array.from(api.historyPointsInRange(points, "1M", now), p => p.price_inr), [49000, 48000, 47000]);
  assert.deepEqual(Array.from(api.historyPointsInRange(points, "3M", now), p => p.price_inr), [49000, 48000, 47000]);
  assert.deepEqual(Array.from(api.historyPointsInRange(points, "1Y", now), p => p.price_inr), [50000, 49000, 48000, 47000]);
  assert.equal(api.historyPointsInRange(points, "Overall", now).length, 4);
});

test("unchanged repeated observations never generate a chart or a change claim", () => {
  const panel = historyPanel();
  const points = Array.from({ length: 13 }, (_, index) => ({
    checked_at: new Date(Date.UTC(2026, 11, 20 + index)).toISOString(),
    price_inr: 49592,
  }));
  api.renderPriceHistory({ price_history_points: points }, "Overall", panel);
  assert.match(panel.nodes["#historySummary"].textContent, /No price change recorded in this range/);
  assert.match(panel.nodes["#historySummary"].textContent, /13 price checks/);
  assert.equal(panel.nodes["#historyChart"].innerHTML, "");
  assert.equal(panel.nodes["#priceChecksDisclosure"].hidden, false);
  assert.match(panel.nodes["#priceChecksList"].innerHTML, /₹49,592/);
});

test("genuine changes render a chart and dated price checks", () => {
  const panel = historyPanel();
  const points = [
    { checked_at: "2026-12-21T10:00:00Z", price_inr: 50392 },
    { checked_at: "2026-12-31T10:00:00Z", price_inr: 38392 },
  ];
  api.renderPriceHistory({ price_history_points: points }, "Overall", panel);
  assert.match(panel.nodes["#historySummary"].textContent, /Recorded price decrease/);
  assert.match(panel.nodes["#historyChart"].innerHTML, /data-points="2"/);
  assert.equal(panel.buttons.find(button => button.dataset.historyRange === "Overall").attrs["aria-pressed"], "true");
});

test("empty and one-observation histories have honest states", () => {
  const empty = historyPanel();
  api.renderPriceHistory({ price_history_points: [] }, "1M", empty);
  assert.match(empty.nodes["#historySummary"].textContent, /No dated price checks/);
  assert.equal(empty.nodes["#priceChecksDisclosure"].hidden, true);

  const one = historyPanel();
  api.renderPriceHistory({
    price_history_points: [{ checked_at: new Date().toISOString(), price_inr: 42000 }],
  }, "Overall", one);
  assert.match(one.nodes["#historySummary"].textContent, /single check cannot establish a price change/);
  assert.equal(one.nodes["#historyChart"].innerHTML, "");
});
