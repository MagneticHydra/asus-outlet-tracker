import { chromium } from "playwright";
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "docs");
const artifacts = path.resolve("artifacts/dashboard-browser");
fs.mkdirSync(artifacts, { recursive: true });

const mime = {
  ".html": "text/html; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".webp": "image/webp",
};

const server = http.createServer((req, res) => {
  const url = new URL(req.url || "/", "http://127.0.0.1");
  const relative = decodeURIComponent(url.pathname === "/" ? "/index.html" : url.pathname);
  const target = path.resolve(root, "." + relative);
  if (target !== root && !target.startsWith(root + path.sep)) {
    res.writeHead(403).end("Forbidden");
    return;
  }
  fs.readFile(target, (error, bytes) => {
    if (error) {
      res.writeHead(404).end("Not found");
      return;
    }
    res.writeHead(200, {
      "content-type": mime[path.extname(target)] || "application/octet-stream",
      "cache-control": "no-store",
    });
    res.end(bytes);
  });
});

const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
const failures = [];
const report = [];
function check(condition, label, detail = "") {
  const result = { status: condition ? "PASS" : "FAIL", label, detail };
  report.push(result);
  if (!condition) failures.push(result);
}
async function run() {
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  const base = "http://127.0.0.1:" + address.port;
  const browser = await chromium.launch({ headless: true, args: ["--no-sandbox"] });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    page.setDefaultTimeout(15000);
    page.on("pageerror", error => failures.push({ status: "FAIL", label: "Browser page error", detail: error.message }));

    await page.goto(base, { waitUntil: "domcontentloaded" });
    await page.locator("#products article").first().waitFor();
    await page.waitForFunction(() => document.querySelector("#products")?.getAttribute("aria-busy") === "false");
    const feedSummary = await page.evaluate(() => ({
      available: document.querySelector("#availableTabCount")?.textContent,
      archived: document.querySelector("#archiveTabCount")?.textContent,
      cards: document.querySelectorAll("#products article").length,
      generated: document.querySelector("#updated")?.textContent,
    }));
    check(feedSummary.cards > 0, "Current JSON feed renders product cards", JSON.stringify(feedSummary));

    const sizes = [
      [1440, 900], [768, 900], [390, 844], [360, 800], [320, 700],
    ];
    for (const [width, height] of sizes) {
      await page.setViewportSize({ width, height });
      for (const theme of ["light", "dark"]) {
        await page.evaluate(value => {
          localStorage.setItem("outlet-theme", value);
          document.documentElement.dataset.theme = value;
        }, theme);
        for (const view of ["available", "archive"]) {
          await page.locator('#catalogTabs [data-view="' + (view === "archive" ? "archive" : "available") + '"]').click();
          await page.locator("#products").waitFor();
          const measurement = await page.evaluate(() => ({
            viewport: window.innerWidth,
            document: document.documentElement.scrollWidth,
            body: document.body.scrollWidth,
            cards: document.querySelectorAll("#products article").length,
            theme: document.documentElement.dataset.theme,
          }));
          check(
            measurement.document <= measurement.viewport && measurement.body <= measurement.viewport,
            "No horizontal overflow · " + width + "×" + height + " · " + theme + " · " + view,
            JSON.stringify(measurement),
          );
          check(
            measurement.theme === theme,
            "Theme applied · " + width + "×" + height + " · " + theme,
            measurement.theme,
          );
          const name = width + "x" + height + "-" + theme + "-" + view + ".png";
          await page.screenshot({ path: path.join(artifacts, name), fullPage: true, animations: "disabled" });
        }
      }
    }

    // Return to desktop/available, search and category controls.
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.locator('#catalogTabs [data-view="available"]').click();
    const beforeSearch = await page.locator("#products article").count();
    await page.locator("#search").fill("X1607");
    const afterSearch = await page.locator("#products article").count();
    check(afterSearch > 0 && afterSearch < beforeSearch, "Search filters the current catalogue", beforeSearch + " → " + afterSearch);
    await page.locator("#search").fill("");
    await page.locator("#filtersToggle").click();
    check(await page.locator("#filterSheet").evaluate(node => node.open), "Filter dialog opens");
    await page.locator("#closeFilters").click();
    check(await page.locator("#filtersToggle").evaluate(node => node.getAttribute("aria-expanded") === "false"), "Filter dialog closes and resets expanded state");

    // Status popover and theme persistence.
    await page.locator("#statusToggle").click();
    check(await page.locator("#system-status").evaluate(node => !node.hidden), "System status popover opens");
    await page.keyboard.press("Escape");
    check(await page.locator("#system-status").evaluate(node => node.hidden), "Escape closes status popover");
    const themeBefore = await page.locator("html").getAttribute("data-theme");
    await page.locator("#themeToggle").click();
    const themeAfter = await page.locator("html").getAttribute("data-theme");
    const storedTheme = await page.evaluate(() => localStorage.getItem("outlet-theme"));
    await page.reload();
    check(themeBefore !== themeAfter && storedTheme === themeAfter && await page.locator("html").getAttribute("data-theme") === themeAfter, "Theme persists across reload", themeBefore + " → " + themeAfter);

    // Load all card images and verify their containing media frames.
    await page.locator('#catalogTabs [data-view="available"]').click();
    const imageReport = await page.evaluate(async () => {
      const images = [...document.querySelectorAll("#products .product-image")];
      for (const image of images) image.loading = "eager";
      await Promise.all(images.map(image => image.complete ? Promise.resolve() : new Promise(resolve => {
        image.addEventListener("load", resolve, { once: true });
        image.addEventListener("error", resolve, { once: true });
        setTimeout(resolve, 12000);
      })));
      return images.map(image => {
        const frame = image.closest(".product-media");
        const a = image.getBoundingClientRect();
        const b = frame.getBoundingClientRect();
        return {
          loaded: image.complete && image.naturalWidth > 0,
          fit: getComputedStyle(image).objectFit,
          transform: getComputedStyle(image).transform,
          withinFrame: a.left >= b.left && a.top >= b.top && a.right <= b.right && a.bottom <= b.bottom,
          frameWidth: Math.round(b.width),
          frameHeight: Math.round(b.height),
          src: image.currentSrc,
        };
      });
    });
    check(imageReport.length > 0 && imageReport.every(item => item.loaded), "All available-card product images load", imageReport.filter(item => !item.loaded).map(item => item.src).join(", "));
    check(imageReport.every(item => item.fit === "contain" && item.transform === "none" && item.withinFrame), "Available-card images are contained without transforms or clipping", imageReport.length + " images checked");

    // Compare: two items, fixed dock during page scroll, vertical + horizontal dialog scroll.
    const compareButtons = page.locator("#products [data-compare]");
    const compareCount = await compareButtons.count();
    check(compareCount >= 5, "At least five cards available for comparison tests", String(compareCount));
    await compareButtons.nth(0).click();
    await compareButtons.nth(1).click();
    const dock = page.locator("#compareDock");
    await dock.waitFor({ state: "visible" });
    const dockBefore = await dock.boundingBox();
    await page.evaluate(() => window.scrollTo(0, 550));
    await wait(180);
    const dockAfter = await dock.boundingBox();
    check(
      !!dockBefore && !!dockAfter && Math.abs(dockBefore.y - dockAfter.y) < 1 && Math.abs(dockBefore.x - dockAfter.x) < 1,
      "Comparison dock remains fixed while the page scrolls",
      JSON.stringify({ before: dockBefore, after: dockAfter }),
    );
    const dockStyle = await dock.evaluate(node => ({
      background: getComputedStyle(node).backgroundColor,
      backdrop: getComputedStyle(node).backdropFilter,
      position: getComputedStyle(node).position,
    }));
    check(dockStyle.position === "fixed" && dockStyle.backdrop === "none", "Comparison dock uses a solid, non-glassy surface", JSON.stringify(dockStyle));
    await page.locator("#compareOpen").click();
    const compareDialog = page.locator("#compareModal");
    const compareBody = page.locator("#compareBody");
    const scrollInfo = await compareBody.evaluate(node => ({
      scrollHeight: node.scrollHeight,
      clientHeight: node.clientHeight,
      scrollWidth: node.scrollWidth,
      clientWidth: node.clientWidth,
    }));
    await compareBody.evaluate(node => { node.scrollTop = 500; node.scrollLeft = node.scrollWidth; });
    const headerHit = await page.evaluate(() => {
      const title = document.querySelector("#compareTitle");
      const close = document.querySelector("#compareClose");
      const a = title.getBoundingClientRect();
      const b = close.getBoundingClientRect();
      return {
        title: document.elementFromPoint(a.left + Math.min(a.width / 2, 60), a.top + a.height / 2)?.id,
        close: document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2)?.id,
        titleVisible: a.top >= 0 && a.bottom <= window.innerHeight,
        closeVisible: b.top >= 0 && b.bottom <= window.innerHeight,
      };
    });
    check(scrollInfo.scrollHeight > scrollInfo.clientHeight && scrollInfo.scrollHeight - scrollInfo.clientHeight >= 500, "Comparison body scrolls vertically by at least 500px", JSON.stringify(scrollInfo));
    check(headerHit.titleVisible && headerHit.closeVisible && headerHit.close === "compareClose", "Comparison title and close remain visible and hit-testable above sticky cells", JSON.stringify(headerHit));
    if (page.viewportSize().width <= 390) {
      check(scrollInfo.scrollWidth > scrollInfo.clientWidth, "Comparison table supports horizontal scrolling on narrow mobile", JSON.stringify(scrollInfo));
    }
    const cmpClose = await page.locator("#compareClose").boundingBox();
    check(cmpClose.width >= 44 && cmpClose.height >= 44 && Math.abs(cmpClose.width - cmpClose.height) < 0.5, "Comparison close button is a 44px circle", JSON.stringify(cmpClose));
    await page.keyboard.press("Escape");
    check(!(await compareDialog.evaluate(node => node.open)), "Escape closes comparison dialog");
    check(await page.evaluate(() => document.activeElement?.id === "compareOpen"), "Closing comparison returns focus to invoking control");
    await page.locator("#compareClear").click();
    check((await page.locator("#compareCount").textContent()).startsWith("0 / 4"), "Clear empties comparison selection");
    // Reselect four; fifth attempt must not exceed the cap.
    for (let i = 0; i < Math.min(5, compareCount); i++) await compareButtons.nth(i).click();
    check((await page.locator("#compareCount").textContent()).startsWith("4 / 4"), "Comparison selection is capped at four products");
    await page.locator("#compareOpen").click();
    await page.locator("#compareClose").click();
    await page.locator("#compareClear").click();

    // Details close-button sizing, label mapping, provenance and gamut.
    await page.setViewportSize({ width: 390, height: 844 });
    const productCard = (sku) => page.locator("#products article").filter({ hasText: sku }).first();
    const openDetails = async sku => {
      const card = productCard(sku);
      await card.waitFor();
      await card.locator("[data-detail]").click();
      await page.locator("#detailModal").waitFor({ state: "visible" });
    };
    await openDetails("90NB16B1-M00150-RF");
    const detailClose390 = await page.locator("#closeModal").boundingBox();
    const labels = await page.locator("#detailBody .spec-item small").allTextContents();
    const detailText = await page.locator("#detailBody").innerText();
    check(detailClose390.width >= 44 && detailClose390.height >= 44 && Math.abs(detailClose390.width - detailClose390.height) < 0.5, "Detail close button is a 44px circle at 390px", JSON.stringify(detailClose390));
    check(["OS", "CPU", "GPU", "RAM", "Display", "Expansion slots"].every(label => labels.includes(label)), "Detail uses shared explicit specification labels", labels.join(", "));
    check(/sRGB:\s*100%/i.test(detailText) && /Color gamut/i.test(detailText), "Sourced 100% sRGB remains visible and structured");
    check(/Specification provenance/i.test(detailText) && /ASUS.*Tech Specs/i.test(detailText), "Specification provenance is visible");
    await page.keyboard.press("Escape");

    await page.setViewportSize({ width: 320, height: 700 });
    await openDetails("90NB0ZR1-M07NA0-RF");
    const detailClose320 = await page.locator("#closeModal").boundingBox();
    const missingText = await page.locator("#detailBody").innerText();
    check(detailClose320.width >= 44 && detailClose320.height >= 44 && Math.abs(detailClose320.width - detailClose320.height) < 0.5, "Detail close button is a 44px circle at 320px", JSON.stringify(detailClose320));
    check(["CPU", "GPU", "RAM", "Storage"].every(label => new RegExp(label + "\\s+Not reported by ASUS").test(missingText)), "Missing core specifications are shown as unavailable, not invented");
    await page.keyboard.press("Escape");

    // Repeated observations and real price changes.
    await page.setViewportSize({ width: 390, height: 844 });
    await openDetails("90NB15Z1-M003H0-RF");
    for (const range of ["1M", "3M", "1Y", "Overall"]) {
      await page.locator('[data-history-range="' + range + '"]').click();
      const windowText = await page.locator("#historyRangeWindow").textContent();
      check(windowText.includes(range), "History range " + range + " uses a labelled calendar window", windowText);
    }
    check(/No price change recorded in this range/.test(await page.locator("#historySummary").textContent()), "Repeated equal prices show no-change state");
    check(await page.locator("#historyChart").locator("svg").count() === 0, "Unchanged history does not draw a trend chart");
    await page.keyboard.press("Escape");
    await openDetails("90NB0ZR1-M07NA0-RF");
    await page.locator('[data-history-range="1M"]').click();
    check(/Recorded price decrease/.test(await page.locator("#historySummary").textContent()), "Genuine price decrease is stated explicitly");
    check(await page.locator("#historyChart").locator("svg").count() === 1, "Genuine price changes render a chart");
    await page.keyboard.press("Escape");

    // Source conflict remains visible where it is present.
    await page.setViewportSize({ width: 1440, height: 900 });
    if (await productCard("90NR0NA1-M00790-RF").count()) {
      await openDetails("90NR0NA1-M00790-RF");
      check(await page.locator(".spec-warning").count() === 1, "Existing ASUS display source-conflict warning is retained");
      await page.keyboard.press("Escape");
    }

    // Dock thumbnails use contain frames.
    await compareButtons.nth(0).click();
    await compareButtons.nth(1).click();
    const thumbInfo = await page.locator("#compareThumbs img").evaluateAll(images => images.map(img => ({
      fit: getComputedStyle(img).objectFit,
      transform: getComputedStyle(img).transform,
      width: img.getBoundingClientRect().width,
      height: img.getBoundingClientRect().height,
      frame: img.closest(".compare-thumb-frame")?.getBoundingClientRect().toJSON(),
    })));
    check(thumbInfo.length >= 1 && thumbInfo.every(img => img.fit === "contain" && img.transform === "none" && img.width > 0 && img.height > 0), "Dock thumbnails use contained, fixed-size image frames", JSON.stringify(thumbInfo));
    await page.locator("#compareClear").click();

    // Reduced-motion must disable control motion.
    await page.emulateMedia({ reducedMotion: "reduce" });
    await openDetails("90NB16B1-M00150-RF");
    const rangeButton = page.locator('[data-history-range="Overall"]');
    await rangeButton.hover();
    const reduced = await rangeButton.evaluate(node => ({
      transform: getComputedStyle(node).transform,
      duration: getComputedStyle(node).transitionDuration,
    }));
    check(reduced.transform === "none" && reduced.duration.split(",").every(value => parseFloat(value) === 0), "Reduced-motion disables magnetic movement and transitions", JSON.stringify(reduced));
    await page.keyboard.press("Escape");

    await page.screenshot({ path: path.join(artifacts, "final-desktop-light-available.png"), fullPage: true, animations: "disabled" });
    console.log(JSON.stringify({ checks: report.length, passed: report.filter(x => x.status === "PASS").length, failed: failures.length, report }, null, 2));
    if (failures.length) process.exitCode = 1;
  } finally {
    await browser.close();
    await new Promise(resolve => server.close(resolve));
  }
}

run().catch(error => {
  console.error(error);
  process.exitCode = 1;
  server.close();
});
