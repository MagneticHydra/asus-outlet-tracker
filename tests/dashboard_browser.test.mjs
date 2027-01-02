import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { chromium } from "playwright";

const baseUrl = process.env.DASHBOARD_URL || "http://127.0.0.1:4173/";
const outputDir = "browser-artifacts";
const viewports = [
  { name: "1440x900", width: 1440, height: 900 },
  { name: "768x900", width: 768, height: 900 },
  { name: "390x844", width: 390, height: 844 },
  { name: "360x800", width: 360, height: 800 },
  { name: "320x700", width: 320, height: 700 },
];
const report = { viewportRuns: [], headerChecks: [], imageChecks: [], interactions: [], warnings: [] };
await mkdir(outputDir, { recursive: true });
const browser = await chromium.launch({ headless: true, args: ["--no-sandbox"] });

async function newPage(viewport, theme, reducedMotion = "no-preference") {
  const context = await browser.newContext({
    viewport: { width: viewport.width, height: viewport.height },
    colorScheme: theme,
    reducedMotion,
    deviceScaleFactor: 1,
  });
  const page = await context.newPage();
  await page.addInitScript(value => {
    if (!localStorage.getItem("outlet-theme")) localStorage.setItem("outlet-theme", value);
  }, theme);
  const pageErrors = [];
  page.on("pageerror", error => pageErrors.push(error.message));
  await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() =>
    document.querySelector("#products")?.getAttribute("aria-busy") === "false"
  );
  assert.ok(await page.locator("#products .product").count() > 0, "product feed should render");
  const closedDialogs = await page.locator("#detailModal, #compareModal").evaluateAll(nodes =>
    nodes.map(node => ({ id: node.id, display: getComputedStyle(node).display, open: node.open }))
  );
  assert.ok(closedDialogs.every(dialog => !dialog.open && dialog.display === "none"),
    "closed dialogs must not occupy page layout: " + JSON.stringify(closedDialogs));
  return { context, page, pageErrors };
}

async function assertNoOverflow(page, label) {
  const result = await page.evaluate(() => ({
    width: window.innerWidth,
    scrollWidth: document.documentElement.scrollWidth,
    bodyScrollWidth: document.body.scrollWidth,
  }));
  assert.ok(result.scrollWidth <= result.width, label + " horizontal overflow: " + JSON.stringify(result));
  assert.ok(result.bodyScrollWidth <= result.width, label + " body overflow: " + JSON.stringify(result));
  return result;
}

async function openProduct(page, partNumber) {
  await page.locator("#search").fill(partNumber);
  const card = page.locator("#products .product").filter({ hasText: partNumber }).first();
  await card.waitFor({ state: "visible" });
  const trigger = card.locator("button[data-detail]");
  await trigger.click();
  await page.locator("#detailModal[open]").waitFor();
  return { card, trigger };
}

async function checkCloseButton(page, viewportName, dialogId) {
  const close = page.locator("#" + dialogId + " .modal-head .close");
  const rect = await close.boundingBox();
  assert.ok(rect, dialogId + " close button has a bounding box");
  assert.ok(rect.width >= 44 && rect.height >= 44, dialogId + " close button is smaller than 44px");
  assert.ok(Math.abs(rect.width - rect.height) < 0.5, dialogId + " close button is not circular");
  report.interactions.push({
    check: "circular 44px close target",
    viewport: viewportName,
    dialog: dialogId,
    width: rect.width,
    height: rect.height,
  });
}

try {
  // Viewport/theme/listing matrix with screenshots.
  for (const viewport of viewports) {
    for (const theme of ["light", "dark"]) {
      const { context, page, pageErrors } = await newPage(viewport, theme);
      const headerAudit = await page.evaluate(() => {
        const link = document.querySelector(".discord-join");
        const brand = document.querySelector(".brand");
        const status = document.querySelector(".status-wrap");
        const theme = document.querySelector(".theme-toggle");
        const icon = link?.querySelector("svg.discord-icon");
        const linkBox = link?.getBoundingClientRect();
        const brandBox = brand?.getBoundingClientRect();
        const statusBox = status?.getBoundingClientRect();
        const livePillBox = status?.querySelector(".live-pill")?.getBoundingClientRect();
        const themeBox = theme?.getBoundingClientRect();
        return {
          width: window.innerWidth,
          theme: document.documentElement.dataset.theme,
          href: link?.getAttribute("href"),
          target: link?.getAttribute("target"),
          rel: link?.getAttribute("rel"),
          ariaLabel: link?.getAttribute("aria-label"),
          visibleText: link?.querySelector(".discord-join-label")?.textContent.trim(),
          minHeight: linkBox?.height,
          linkBox: linkBox ? { x: linkBox.x, y: linkBox.y, right: linkBox.right, bottom: linkBox.bottom, width: linkBox.width } : null,
          brandBox: brandBox ? { x: brandBox.x, right: brandBox.right, bottom: brandBox.bottom } : null,
          statusBox: statusBox ? { x: statusBox.x, y: statusBox.y, right: statusBox.right, bottom: statusBox.bottom } : null,
          livePillBox: livePillBox ? { x: livePillBox.x, y: livePillBox.y, right: livePillBox.right, bottom: livePillBox.bottom, width: livePillBox.width } : null,
          themeBox: themeBox ? { x: themeBox.x, y: themeBox.y, right: themeBox.right, bottom: themeBox.bottom } : null,
          mobileLabelHidden: link ? getComputedStyle(link.querySelector(".discord-join-label")).display === "none" : false,
          iconColor: icon ? getComputedStyle(icon).color : null,
          svgAriaHidden: icon?.getAttribute("aria-hidden"),
          svgFocusable: icon?.getAttribute("focusable"),
          pathCount: icon?.querySelectorAll("path").length || 0,
          externalIconAssets: Boolean(link?.querySelector("img, image, use[href], iframe")),
        };
      });
      assert.equal(headerAudit.href, "https://discord.gg/aTuFtvQGF4", "Discord invite href must be exact");
      assert.equal(headerAudit.target, "_blank", "Discord invite must open a new tab");
      assert.deepEqual(headerAudit.rel.split(" ").sort(), ["noopener", "noreferrer"]);
      assert.equal(headerAudit.ariaLabel, "Join the ASUS Outlet Radar Discord server");
      assert.equal(headerAudit.visibleText, "Join Discord");
      assert.ok(headerAudit.minHeight >= 44, "Discord link must be at least 44px high");
      assert.equal(headerAudit.iconColor, "rgb(88, 101, 242)", "Discord icon must remain blurple in both themes");
      assert.equal(headerAudit.svgAriaHidden, "true");
      assert.equal(headerAudit.svgFocusable, "false");
      assert.ok(headerAudit.pathCount > 0, "inline Discord logo path must render");
      assert.equal(headerAudit.externalIconAssets, false, "Discord logo must not depend on an external image");
      if (viewport.width <= 700) {
        assert.ok(headerAudit.statusBox.y >= headerAudit.linkBox.bottom - 1,
          "mobile scraper status must sit below the brand/action row");
        assert.ok(Math.abs(headerAudit.linkBox.y - headerAudit.themeBox.y) <= 1,
          "mobile expanded Discord button must sit beside the theme toggle");
        assert.ok(headerAudit.linkBox.right <= headerAudit.themeBox.x - 8,
          "mobile Join Discord button must sit immediately before the theme toggle");
        assert.ok(headerAudit.brandBox.right <= headerAudit.linkBox.x - 8,
          "mobile brand must remain separated from the Discord button");
        assert.ok(Math.abs(headerAudit.livePillBox.x - headerAudit.linkBox.x) <= 1,
          "mobile scraper pill must start at the Discord button's left edge");
        assert.ok(Math.abs(headerAudit.livePillBox.right - headerAudit.themeBox.right) <= 1,
          "mobile scraper pill must end at the theme toggle's right edge");
        assert.ok(Math.abs(headerAudit.livePillBox.y - headerAudit.statusBox.y) <= 1,
          "mobile scraper pill must fill its aligned status row");
        assert.ok(headerAudit.linkBox.width > 100,
          "mobile Discord control must remain expanded with its label");
        assert.equal(headerAudit.mobileLabelHidden, false, "mobile Join Discord label must remain visible");
      } else {
        assert.ok(headerAudit.brandBox.right <= headerAudit.statusBox.x + 1,
          "desktop scraper control must follow the brand");
        assert.ok(headerAudit.statusBox.right <= headerAudit.linkBox.x + 1,
          "desktop Join Discord control must follow scraper status");
        assert.ok(headerAudit.linkBox.right <= headerAudit.themeBox.x + 1,
          "desktop theme toggle must follow Join Discord");
        assert.equal(headerAudit.mobileLabelHidden, false, "desktop Join Discord label should remain visible");
      }
      await page.locator(".site-header").screenshot({
        path: outputDir + "/header-" + viewport.name + "-" + theme + ".png",
      });
      report.headerChecks = report.headerChecks || [];
      report.headerChecks.push(headerAudit);
      for (const view of ["available", "archive"]) {
        await page.locator('.catalog-tab[data-view="' + (view === "archive" ? "archive" : "available") + '"]').click();
        await page.waitForTimeout(100);
        const metrics = await assertNoOverflow(page, viewport.name + " " + theme + " " + view);
        await page.screenshot({
          path: outputDir + "/" + viewport.name + "-" + theme + "-" + view + ".png",
          fullPage: true,
        });
        report.viewportRuns.push({ viewport: viewport.name, theme, view, ...metrics });
      }
      assert.deepEqual(pageErrors, [], "uncaught page errors at " + viewport.name + " " + theme);
      await context.close();
    }
  }

  // Discord link: keyboard focus, hover/active states and real _blank target behavior.
  {
    const { context, page } = await newPage(viewports[0], "light");
    const link = page.locator(".discord-join");
    await page.keyboard.press("Tab");
    assert.equal(await page.evaluate(() => document.activeElement?.classList.contains("brand")), true,
      "brand should be the first keyboard focus target");
    await page.keyboard.press("Tab");
    assert.equal(await page.evaluate(() => document.activeElement?.id === "statusToggle"), true,
      "scraper status should follow the brand in keyboard order");
    await page.keyboard.press("Tab");
    assert.equal(await link.evaluate(el => el === document.activeElement), true,
      "Join Discord should follow scraper status in keyboard order");
    const focusStyle = await link.evaluate(el => ({
      outlineStyle: getComputedStyle(el).outlineStyle,
      outlineWidth: getComputedStyle(el).outlineWidth,
      outlineColor: getComputedStyle(el).outlineColor,
    }));
    assert.notEqual(focusStyle.outlineStyle, "none", "keyboard focus ring must be visible");
    assert.ok(parseFloat(focusStyle.outlineWidth) >= 2, "keyboard focus ring must be clearly visible");

    await page.mouse.move(0, 0);
    const baseStyle = await link.evaluate(el => ({
      background: getComputedStyle(el).backgroundColor,
      border: getComputedStyle(el).borderColor,
    }));
    await link.hover();
    await page.waitForFunction(() => document.querySelector(".discord-join")?.matches(":hover"));
    await page.waitForTimeout(200); // let the 150ms surface transition finish before measuring.
    const hoverStyle = await link.evaluate(el => ({
      matchesHover: el.matches(":hover"),
      background: getComputedStyle(el).backgroundColor,
      border: getComputedStyle(el).borderColor,
      shadow: getComputedStyle(el).boxShadow,
    }));
    assert.equal(hoverStyle.matchesHover, true, "pointer should be over Join Discord during hover measurement");
    assert.ok(baseStyle.background !== hoverStyle.background ||
      baseStyle.border !== hoverStyle.border ||
      (hoverStyle.shadow !== "none" && !hoverStyle.shadow.includes(", 0)")),
      "hover state must visibly change the button surface, border or non-transparent shadow: " +
      JSON.stringify({ baseStyle, hoverStyle }));

    const box = await link.boundingBox();
    await link.evaluate(el => el.addEventListener("click", event => event.preventDefault(), { once: true }));
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.waitForTimeout(25);
    const activeStyle = await link.evaluate(el => ({
      active: el.matches(":active"),
      transform: getComputedStyle(el).transform,
    }));
    assert.equal(activeStyle.active, true, "pressed link should enter its active state");
    assert.notEqual(activeStyle.transform, "none", "pressed link should show its active feedback");
    assert.notEqual(activeStyle.transform, "matrix(1, 0, 0, 1, 0, 0)",
      "pressed link should actually scale while active");
    await page.mouse.up();

    await context.route("https://discord.gg/**", route => route.fulfill({
      status: 200,
      contentType: "text/html",
      body: "<!doctype html><title>Invite target test</title>",
    }));
    const popupPromise = context.waitForEvent("page");
    await link.click();
    const invitePage = await popupPromise;
    await invitePage.waitForLoadState("load");
    assert.equal(invitePage.url(), "https://discord.gg/aTuFtvQGF4",
      "clicking Join Discord must open the exact invite URL in a separate tab");
    assert.equal(await invitePage.evaluate(() => window.opener === null), true,
      "noopener must leave the new invite page without an opener");
    await invitePage.close();
    report.interactions.push({
      check: "Discord invite exact href, target=_blank, noopener/noreferrer, opener isolation, inline blurple icon, keyboard focus, hover and active states",
      focusStyle,
      baseStyle,
      hoverStyle,
      activeStyle,
      result: "passed",
    });
    await context.close();
  }

  // Search, filter, sort, theme persistence and status popover.
  {
    const { context, page } = await newPage(viewports[0], "light");
    await page.locator("#search").fill("90NB16B1-M00150-RF");
    assert.equal(await page.locator("#products .product").count(), 1, "search should find exact part number");
    await page.locator("#search").fill("");
    await page.locator("#filtersToggle").click();
    await page.locator("#filterSheet[open]").waitFor();
    await page.locator('#categories [data-cat="vivobook"]').click();
    await page.locator("#sort").selectOption("price-desc");
    await page.locator("#applyFilters").click();
    assert.ok(await page.locator("#products .product").count() > 0, "category filter should preserve matching products");
    await page.locator("#statusToggle").click();
    assert.equal(await page.locator("#system-status").isVisible(), true, "status popover should open");
    await page.keyboard.press("Escape");
    assert.equal(await page.locator("#system-status").isVisible(), false, "Escape should close status popover");
    await page.locator("#themeToggle").click();
    assert.equal(await page.locator("html").getAttribute("data-theme"), "dark", "theme toggle should switch theme");
    assert.equal(await page.evaluate(() => localStorage.getItem("outlet-theme")), "dark", "theme choice should be stored");
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => document.querySelector("#products")?.getAttribute("aria-busy") === "false");
    assert.equal(await page.locator("html").getAttribute("data-theme"), "dark", "theme should persist after reload");
    report.interactions.push({ check: "search, category filter, sort, status popover, theme persistence", result: "passed" });
    await context.close();
  }

  // All card images in available and archived views: containment + loaded-state report.
  {
    const { context, page } = await newPage(viewports[0], "light");
    for (const view of ["available", "archive"]) {
      await page.locator('.catalog-tab[data-view="' + (view === "archive" ? "archive" : "available") + '"]').click();
      await page.locator(".product-image").evaluateAll(images => images.forEach(img => { img.loading = "eager"; }));
      await page.waitForTimeout(1800);
      const stats = await page.locator(".product-image").evaluateAll(images => images.map(img => {
        const frame = img.closest(".product-media");
        const imageRect = img.getBoundingClientRect();
        const frameRect = frame.getBoundingClientRect();
        const style = getComputedStyle(img);
        return {
          src: img.currentSrc || img.src,
          loaded: img.complete && img.naturalWidth > 0,
          naturalWidth: img.naturalWidth,
          fit: style.objectFit,
          contained: imageRect.left >= frameRect.left - 1 &&
            imageRect.top >= frameRect.top - 1 &&
            imageRect.right <= frameRect.right + 1 &&
            imageRect.bottom <= frameRect.bottom + 1,
        };
      }));
      const invalid = stats.filter(item => item.fit !== "contain" || !item.contained);
      assert.deepEqual(invalid, [], view + " product images must remain inside their own media frame");
      report.imageChecks.push({
        view,
        total: stats.length,
        loaded: stats.filter(item => item.loaded).length,
        failedToLoad: stats.filter(item => !item.loaded).length,
        invalidContainment: invalid.length,
      });
      if (stats.some(item => !item.loaded)) {
        report.warnings.push(view + " contains image URLs that did not load in the test browser; see imageChecks.");
      }
    }
    await context.close();
  }

  // Comparison: select 2–4, limit 4, vertical/horizontal body scroll, fixed header, focus and clear/reselect.
  for (const viewport of [viewports[0], viewports[2], viewports[4]]) {
    const { context, page } = await newPage(viewport, "light");
    const compareButtons = page.locator('#products button[data-compare]');
    const count = await compareButtons.count();
    assert.ok(count >= 5, "at least five available products needed to test compare limit");
    for (let i = 0; i < 4; i++) await compareButtons.nth(i).click();
    assert.equal(await page.locator("#compareCount").textContent(), "4 / 4 selected");
    await compareButtons.nth(4).click();
    assert.match(await page.locator("#toastRegion").textContent(), /limited to 4/);
    const dock = page.locator("#compareDock");
    await dock.waitFor({ state: "visible" });
    const dockBefore = await dock.boundingBox();
    await page.evaluate(() => window.scrollTo(0, 1100));
    await page.waitForTimeout(250);
    const dockAfter = await dock.boundingBox();
    assert.ok(dockBefore && dockAfter, "comparison dock should have a rectangle");
    assert.ok(Math.abs(dockBefore.x - dockAfter.x) <= 1 && Math.abs(dockBefore.y - dockAfter.y) <= 1,
      "comparison dock should remain fixed during page scrolling");
    const dockMaterial = await dock.evaluate(el => ({
      position: getComputedStyle(el).position,
      background: getComputedStyle(el).backgroundColor,
      opacity: getComputedStyle(el).opacity,
    }));
    assert.equal(dockMaterial.position, "fixed");
    assert.equal(dockMaterial.opacity, "1");
    assert.ok(!dockMaterial.background.endsWith(", 0)"), "dock background should be opaque");
    await page.waitForFunction(() => Array.from(document.querySelectorAll("#compareThumbs img"))
      .every(img => img.complete && img.naturalWidth > 0), null, { timeout: 10000 });
    const dockThumbStats = await page.locator("#compareThumbs .compare-thumb-frame").evaluateAll(frames => frames.map(frame => {
      const img = frame.querySelector("img");
      const frameRect = frame.getBoundingClientRect();
      const imageRect = img?.getBoundingClientRect();
      return {
        loaded: Boolean(img && img.complete && img.naturalWidth > 0),
        fit: img ? getComputedStyle(img).objectFit : null,
        contained: Boolean(imageRect && imageRect.left >= frameRect.left - 1 &&
          imageRect.top >= frameRect.top - 1 && imageRect.right <= frameRect.right + 1 &&
          imageRect.bottom <= frameRect.bottom + 1),
      };
    }));
    assert.equal(dockThumbStats.length, 4, "dock should show all four selected product thumbnails");
    assert.ok(dockThumbStats.every(item => item.loaded && item.fit === "contain" && item.contained),
      "dock thumbnails must load and remain contained: " + JSON.stringify(dockThumbStats));

    await page.locator("#compareOpen").click();
    const dialog = page.locator("#compareModal");
    await dialog.waitFor({ state: "visible" });
    await checkCloseButton(page, viewport.name, "compareModal");
    if (viewport.width <= 600) {
      await page.locator(".site-header").screenshot({
        path: outputDir + "/header-under-compare-modal-" + viewport.name + ".png",
      });
    }
    await page.waitForFunction(() => Array.from(document.querySelectorAll("#compareBody .compare-product img"))
      .every(img => img.complete && img.naturalWidth > 0), null, { timeout: 10000 });
    const compareThumbStats = await page.locator("#compareBody .compare-product .compare-thumb-frame").evaluateAll(frames => frames.map(frame => {
      const img = frame.querySelector("img");
      const frameRect = frame.getBoundingClientRect();
      const imageRect = img?.getBoundingClientRect();
      return {
        loaded: Boolean(img && img.complete && img.naturalWidth > 0),
        fit: img ? getComputedStyle(img).objectFit : null,
        contained: Boolean(imageRect && imageRect.left >= frameRect.left - 1 &&
          imageRect.top >= frameRect.top - 1 && imageRect.right <= frameRect.right + 1 &&
          imageRect.bottom <= frameRect.bottom + 1),
      };
    }));
    assert.equal(compareThumbStats.length, 4, "comparison table should show all four product thumbnails");
    assert.ok(compareThumbStats.every(item => item.loaded && item.fit === "contain" && item.contained),
      "comparison thumbnails must load and remain contained: " + JSON.stringify(compareThumbStats));

    const body = page.locator("#compareBody");
    const dimensions = await body.evaluate(el => ({
      scrollHeight: el.scrollHeight,
      clientHeight: el.clientHeight,
      scrollWidth: el.scrollWidth,
      clientWidth: el.clientWidth,
    }));
    assert.ok(dimensions.scrollHeight > dimensions.clientHeight, "comparison body should scroll vertically");
    assert.ok(dimensions.scrollWidth > dimensions.clientWidth,
      "four-product comparison should support horizontal scrolling at every tested width: " + JSON.stringify(dimensions));
    let mobileColumnWidths = null;
    if (viewport.width <= 600) {
      mobileColumnWidths = await body.evaluate(el => ({
        label: el.querySelector("thead th:first-child").getBoundingClientRect().width,
        product: el.querySelector("thead th:nth-child(2)").getBoundingClientRect().width,
        availableProductWidth: el.clientWidth - el.querySelector("thead th:first-child").getBoundingClientRect().width,
      }));
      assert.ok(Math.abs(mobileColumnWidths.label - 136) <= 1,
        "mobile specification column should use its compact fixed width: " + JSON.stringify(mobileColumnWidths));
      assert.ok(Math.abs(mobileColumnWidths.product - Math.min(210, mobileColumnWidths.availableProductWidth)) <= 1,
        "mobile product columns should fit the visible pane beside the pinned label: " + JSON.stringify(mobileColumnWidths));
    }

    const edgeBeforeScroll = await body.evaluate(el => {
      const box = el.getBoundingClientRect();
      const head = el.querySelector("thead th:first-child").getBoundingClientRect();
      const row = el.querySelector("tbody tr:first-child th:first-child").getBoundingClientRect();
      return { bodyLeft: box.left, headerLeft: head.left, rowLabelLeft: row.left, scrollLeft: el.scrollLeft };
    });
    assert.ok(Math.abs(edgeBeforeScroll.headerLeft - edgeBeforeScroll.bodyLeft) <= 1,
      "specification header must start flush with the comparison box: " + JSON.stringify(edgeBeforeScroll));
    assert.ok(Math.abs(edgeBeforeScroll.rowLabelLeft - edgeBeforeScroll.bodyLeft) <= 1,
      "specification row labels must start flush with the comparison box: " + JSON.stringify(edgeBeforeScroll));

    await body.evaluate(el => { el.scrollLeft = el.scrollWidth; });
    await page.waitForTimeout(80);
    const edgeAfterScroll = await body.evaluate(el => {
      const box = el.getBoundingClientRect();
      const head = el.querySelector("thead th:first-child").getBoundingClientRect();
      const row = el.querySelector("tbody tr:first-child th:first-child").getBoundingClientRect();
      const lastProduct = el.querySelector("thead th:last-child").getBoundingClientRect();
      const pinnedLabel = el.querySelector("thead th:first-child").getBoundingClientRect();
      return {
        bodyLeft: box.left,
        headerLeft: head.left,
        rowLabelLeft: row.left,
        pinnedLabelRight: pinnedLabel.right,
        lastProductLeft: lastProduct.left,
        lastProductRight: lastProduct.right,
        bodyRight: box.right,
        scrollLeft: el.scrollLeft,
        maxScrollLeft: el.scrollWidth - el.clientWidth,
      };
    });
    assert.ok(edgeAfterScroll.scrollLeft > 0 && edgeAfterScroll.maxScrollLeft > 0,
      "comparison should have a working horizontal scroll range: " + JSON.stringify(edgeAfterScroll));
    assert.ok(Math.abs(edgeAfterScroll.headerLeft - edgeAfterScroll.bodyLeft) <= 1,
      "sticky specification header must stay flush left after sideways scrolling: " + JSON.stringify(edgeAfterScroll));
    assert.ok(Math.abs(edgeAfterScroll.rowLabelLeft - edgeAfterScroll.bodyLeft) <= 1,
      "sticky specification labels must stay flush left after sideways scrolling: " + JSON.stringify(edgeAfterScroll));
    assert.ok(edgeAfterScroll.lastProductLeft >= edgeAfterScroll.pinnedLabelRight - 1 &&
      edgeAfterScroll.lastProductRight <= edgeAfterScroll.bodyRight + 1,
      "the final product column should be fully visible to the right of the pinned label: " + JSON.stringify(edgeAfterScroll));

    const before = await page.locator("#compareTitle").boundingBox();
    await body.evaluate(el => {
      el.scrollTop = 500;
      el.scrollLeft = Math.max(0, el.scrollWidth - el.clientWidth);
    });
    const after = await page.locator("#compareTitle").boundingBox();
    assert.ok(before && after && Math.abs(before.y - after.y) < 1, "comparison title should not move with body scroll");
    const hitTest = await page.evaluate(() => {
      const title = document.querySelector("#compareTitle");
      const rect = title.getBoundingClientRect();
      const hit = document.elementFromPoint(rect.left + Math.min(8, rect.width / 2), rect.top + rect.height / 2);
      return Boolean(hit && (hit === title || title.contains(hit) || hit.closest(".modal-head")));
    });
    assert.equal(hitTest, true, "compare header should remain above sticky table cells");
    await page.screenshot({ path: outputDir + "/compare-" + viewport.name + ".png", fullPage: true });
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => document.querySelector("#compareModal")?.open === false);
    assert.equal(await page.evaluate(() => document.activeElement?.id), "compareOpen",
      "focus should return to comparison opener after Escape");
    await page.locator("#compareClear").click();
    await page.waitForFunction(() => document.querySelector("#compareDock")?.hidden === true);
    await compareButtons.nth(0).click();
    await compareButtons.nth(1).click();
    await page.locator("#compareOpen").click();
    await page.locator("#compareClose").click();
    await page.waitForFunction(() => document.querySelector("#compareModal")?.open === false);
    await page.locator("#compareClear").click();

    // Three products must overflow horizontally on desktop as well as mobile.
    for (let i = 0; i < 3; i++) await compareButtons.nth(i).click();
    await page.locator("#compareOpen").click();
    const threeBody = page.locator("#compareBody");
    const threeProductCount = await page.locator("#compareBody .compare-product").count();
    assert.equal(threeProductCount, 3, "three-product comparison should render exactly three product columns");
    const threeMetrics = await threeBody.evaluate(el => ({ scrollWidth: el.scrollWidth, clientWidth: el.clientWidth }));
    assert.ok(threeMetrics.scrollWidth > threeMetrics.clientWidth,
      "three-product comparison should allow horizontal scrolling: " + JSON.stringify(threeMetrics));
    await threeBody.evaluate(el => { el.scrollLeft = el.scrollWidth; });
    await page.waitForTimeout(80);
    const threeSticky = await threeBody.evaluate(el => {
      const box = el.getBoundingClientRect();
      const label = el.querySelector("tbody tr:first-child th:first-child").getBoundingClientRect();
      const pinnedLabel = el.querySelector("thead th:first-child").getBoundingClientRect();
      const last = el.querySelector("thead th:last-child").getBoundingClientRect();
      return {
        bodyLeft: box.left,
        labelLeft: label.left,
        pinnedLabelRight: pinnedLabel.right,
        lastLeft: last.left,
        lastRight: last.right,
        bodyRight: box.right,
      };
    });
    assert.ok(Math.abs(threeSticky.labelLeft - threeSticky.bodyLeft) <= 1,
      "three-product row labels must stay pinned to the far-left edge: " + JSON.stringify(threeSticky));
    assert.ok(threeSticky.lastLeft >= threeSticky.pinnedLabelRight - 1 &&
      threeSticky.lastRight <= threeSticky.bodyRight + 1,
      "third product column must be fully visible to the right of the pinned label: " + JSON.stringify(threeSticky));
    await page.screenshot({ path: outputDir + "/compare-three-products-" + viewport.name + ".png", fullPage: true });
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => document.querySelector("#compareModal")?.open === false);
    await page.locator("#compareClear").click();

    report.interactions.push({
      check: "compare selection, four-item cap, three/four-product horizontal scroll, flush-left sticky labels, fixed dock, Escape/focus return, clear/reselect",
      viewport: viewport.name,
      dockBefore,
      dockAfter,
      dockMaterial,
      bodyDimensions: dimensions,
      mobileColumnWidths,
      threeProductMetrics: threeMetrics,
      threeSticky,
      dockThumbs: dockThumbStats,
      comparisonThumbs: compareThumbStats,
      result: "passed",
    });
    await context.close();
  }

  // Detail dialog, round close target, shared labels, provenance and missing-spec honesty.
  for (const viewport of [viewports[2], viewports[4]]) {
    const { context, page } = await newPage(viewport, "light");
    const { trigger } = await openProduct(page, "90NB16B1-M00150-RF");
    await checkCloseButton(page, viewport.name, "detailModal");
    await page.locator(".site-header").screenshot({
      path: outputDir + "/header-under-detail-modal-" + viewport.name + ".png",
    });
    const labels = await page.locator("#detailBody .spec-item small").allTextContents();
    for (const required of ["OS", "CPU", "GPU", "RAM", "Display", "Expansion slots"]) {
      assert.ok(labels.includes(required), "shared specification label missing: " + required);
    }
    const detailText = await page.locator("#detailBody").innerText();
    assert.match(detailText, /sRGB:\s*100%/, "sourced sRGB value should remain visible");
    assert.ok(await page.locator("#detailBody .spec-source-links a").count() > 0, "ASUS spec source should be linked");
    await page.screenshot({ path: outputDir + "/details-srgb-" + viewport.name + ".png", fullPage: true });
    await page.locator("#closeModal").click();
    await page.waitForFunction(() => document.querySelector("#detailModal")?.open === false);
    assert.equal(await trigger.evaluate(el => el === document.activeElement), true, "detail focus should return to opener");

    await page.locator('.catalog-tab[data-view="archive"]').click();
    await openProduct(page, "90NB17T2-M00070-RF");
    const missingText = await page.locator("#detailBody").innerText();
    assert.match(missingText, /Not captured yet/);
    for (const label of ["RAM", "Storage"]) {
      const row = page.locator("#detailBody .spec-item").filter({ has: page.locator("small", { hasText: label }) });
      assert.ok(await row.count() > 0, "missing core specification row should be visible: " + label);
      assert.match(await row.first().innerText(), /Not captured yet/);
    }
    for (const label of ["CPU", "GPU"]) {
      const row = page.locator("#detailBody .spec-item").filter({ has: page.locator("small", { hasText: label }) });
      assert.ok(await row.count() > 0, "captured core specification row should be visible: " + label);
      assert.doesNotMatch(await row.first().innerText(), /Not captured yet/,
        "captured " + label + " value should not be downgraded to missing");
    }
    assert.ok(await page.locator("#detailBody .spec-provenance").count() === 1);
    await page.locator("#closeModal").click();
    await page.locator('.catalog-tab[data-view="available"]').click();

    // Archived TUF F16: the conflicting 165Hz listing copy vs 144Hz ASUS model-family spec must be explicit.
    await page.locator('.catalog-tab[data-view="archive"]').click();
    await openProduct(page, "90NR0NA1-M00790-RF");
    const conflict = page.locator("#detailBody .spec-warning");
    assert.equal(await conflict.count(), 1, "known ASUS display-source conflict must be disclosed");
    const conflictText = await conflict.innerText();
    assert.match(conflictText, /ASUS source conflict/);
    assert.match(conflictText, /165Hz/);
    assert.match(conflictText, /144Hz/);
    assert.ok(await page.locator("#detailBody .spec-source-links a").count() > 0,
      "conflict warning should retain the ASUS source link");
    await conflict.scrollIntoViewIfNeeded();
    const conflictVisibility = await conflict.evaluate(el => {
      const rect = el.getBoundingClientRect();
      const body = el.closest(".modal-body").getBoundingClientRect();
      return {
        visibleInsideDialog: rect.height > 0 && rect.top >= body.top - 1 && rect.bottom <= body.bottom + 1,
        warningTop: rect.top,
        warningBottom: rect.bottom,
        bodyTop: body.top,
        bodyBottom: body.bottom,
      };
    });
    assert.equal(conflictVisibility.visibleInsideDialog, true,
      "source-conflict warning should be visible when scrolled inside the detail dialog");
    await page.screenshot({ path: outputDir + "/details-source-conflict-visible-" + viewport.name + ".png" });
    await page.locator("#closeModal").click();
    await page.locator('.catalog-tab[data-view="available"]').click();
    report.interactions.push({ check: "detail close size, shared labels, sRGB, missing specs, provenance and visible ASUS source-conflict warning", viewport: viewport.name, conflictText, conflictVisibility, result: "passed" });

    // Repeated-price history: all four controls must use real date windows and remain unchanged.
    await openProduct(page, "90NB17I3-M00RU0-RF");
    for (const range of ["1M", "3M", "1Y", "Overall"]) {
      await page.locator('[data-history-range="' + range + '"]').click();
      assert.equal(await page.locator('[data-history-range="' + range + '"]').getAttribute("aria-pressed"), "true");
      assert.match(await page.locator("#historySummary").textContent(), /No price change recorded in this range/);
    }
    await page.locator("#closeModal").click();

    // A genuine history change must be described as a dated drop.
    await openProduct(page, "90NB0ZR1-M07NA0-RF");
    await page.locator('[data-history-range="Overall"]').click();
    assert.match(await page.locator("#historySummary").textContent(), /Recorded price decrease/);
    await page.screenshot({ path: outputDir + "/history-" + viewport.name + ".png", fullPage: true });
    await page.locator("#closeModal").click();
    report.interactions.push({ check: "1M/3M/1Y/Overall and unchanged/genuine-change states", viewport: viewport.name, result: "passed" });
    await context.close();
  }


  // Icon-only controls: every visible icon button must provide a circular 44×44 target.
  for (const viewport of [viewports[2], viewports[4]]) {
    const { context, page } = await newPage(viewport, "light");
    await page.locator("#search").fill("90NB16B1-M00150-RF");
    assert.ok(await page.locator("#products .product").count() > 0,
      "icon-control audit needs at least one visible product card");
    await page.locator("#filtersToggle").click();
    const filterClose = page.locator("#closeFilters");
    await filterClose.waitFor({ state: "visible" });
    const controls = await page.locator('button[aria-label]').evaluateAll(nodes => nodes
      .filter(button => button.getClientRects().length > 0 &&
        !button.closest("dialog:not([open])") &&
        button.children.length > 0 &&
        Array.from(button.children).every(child => child.matches("svg.icon")))
      .map(button => {
        const rect = button.getBoundingClientRect();
        return {
          id: button.id,
          label: button.getAttribute("aria-label"),
          width: rect.width,
          height: rect.height,
          borderRadius: getComputedStyle(button).borderRadius,
        };
      }));
    assert.ok(controls.length > 0, "icon-only controls should be present");
    for (const control of controls) {
      assert.ok(control.width >= 44 && control.height >= 44,
        "icon control must be at least 44×44: " + JSON.stringify(control));
      assert.equal(control.borderRadius, "50%", "icon control must be circular: " + JSON.stringify(control));
    }
    const filterRemove = page.locator("#activeFilters .filter-pill button").first();
    const filterRemoveBox = await filterRemove.boundingBox();
    assert.ok(filterRemoveBox && filterRemoveBox.width >= 44 && filterRemoveBox.height >= 44,
      "active-filter remove icon must have a 44×44 target");
    await page.locator("#closeFilters").click();
    report.interactions.push({
      check: "all visible icon-only controls are circular 44×44 minimum including active-filter removal",
      viewport: viewport.name,
      iconControls: controls.length,
      filterRemove: filterRemoveBox,
      result: "passed",
    });
    await context.close();
  }

  // Reduced motion disables magnetic tracking and transform-based movement.
  {
    const { context, page } = await newPage(viewports[2], "light", "reduce");
    await openProduct(page, "90NB17I3-M00RU0-RF");
    const pill = page.locator('[data-history-range="1M"]');
    const before = await pill.boundingBox();
    await pill.hover();
    await page.mouse.move((before?.x || 0) + (before?.width || 0) - 1, (before?.y || 0) + (before?.height || 0) - 1);
    const motion = await pill.evaluate(el => ({
      preference: matchMedia("(prefers-reduced-motion: reduce)").matches,
      transform: getComputedStyle(el).transform,
      transitionDuration: getComputedStyle(el).transitionDuration,
    }));
    assert.equal(motion.preference, true);
    assert.equal(motion.transform, "none", "magnetic translation should be disabled for reduced motion");
    await page.screenshot({ path: outputDir + "/reduced-motion-390.png" });
    report.interactions.push({ check: "prefers-reduced-motion", motion, result: "passed" });
    await context.close();
  }

  console.log(JSON.stringify(report, null, 2));
} catch (error) {
  console.error(JSON.stringify(report, null, 2));
  throw error;
} finally {
  await browser.close();
}
