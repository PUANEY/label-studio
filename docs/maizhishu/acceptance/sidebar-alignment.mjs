// Run against a local Django instance with a disposable demo administrator.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright-core");
const { MZS_EMAIL, MZS_PASSWORD, CHROMIUM_PATH, MZS_URL = "http://127.0.0.1:8082" } = process.env;
assert(MZS_EMAIL && MZS_PASSWORD && ["127.0.0.1", "localhost"].includes(new URL(MZS_URL).hostname));
const output = resolve(process.env.MZS_OUTPUT || "mzs-results");
await mkdir(output, { recursive: true });

const browser = await chromium.launch({ executablePath: CHROMIUM_PATH });
try {
  const page = await browser.newPage({ baseURL: MZS_URL, viewport: { width: 1440, height: 900 } });
  const nav = page.getByTestId("mzs-sidebar");
  const toggle = nav.getByTestId("mzs-sidebar-toggle");
  const system = nav.getByTestId("mzs-nav-group-system");
  const icons = () =>
    nav.locator('.mzs-nav-item[data-depth="0"]').evaluateAll((items) =>
      items.map((item) => {
        const rect = item.querySelector("svg").getBoundingClientRect();
        return { id: item.dataset.testid, x: rect.x, center: rect.x + rect.width / 2 };
      }),
    );

  await page.goto("/user/login/", { waitUntil: "domcontentloaded" });
  await page.locator("#email").fill(MZS_EMAIL);
  await page.locator("#password").fill(MZS_PASSWORD);
  await page.locator('button[type="submit"]').click();
  await page.getByTestId("mzs-overview").waitFor({ state: "visible" });
  await system.click();
  const child = nav.getByTestId("mzs-nav-system_users");
  await child.waitFor({ state: "visible" });
  await page.mouse.move(400, 450);

  const expanded = await icons();
  console.log("Expanded", expanded);
  for (const id of ["home", "group-data", "group-model_management", "group-delivery_management", "group-system"]) {
    assert(
      expanded.some((item) => item.id === `mzs-nav-${id}`),
      `Missing ${id}`,
    );
  }
  assert.equal(new Set(expanded.map(({ x }) => x)).size, 1, "Expanded top-level icons share one x coordinate");
  assert.equal(await child.evaluate((item) => getComputedStyle(item).paddingLeft), "44px");
  await page.screenshot({ path: resolve(output, "sidebar-expanded.png"), animations: "disabled" });

  await toggle.click();
  await system.waitFor({ state: "hidden" });
  await nav.getByTestId("mzs-nav-system_users").waitFor({ state: "visible" });
  await page.waitForFunction(() => {
    const aside = document.querySelector(".mzs-sidebar--collapsed").closest("aside");
    return aside.getAnimations().every((animation) => animation.playState === "finished");
  });
  await page.mouse.move(400, 450);
  const collapsed = await icons();
  console.log("Collapsed", collapsed);
  assert.equal(new Set(collapsed.map(({ x }) => x)).size, 1, "Collapsed icons share one x coordinate");
  const center = await nav.locator(".mzs-sidebar-links").evaluate((links) => {
    const rect = links.getBoundingClientRect();
    return rect.x + rect.width / 2;
  });
  assert(
    collapsed.every((icon) => Math.abs(icon.center - center) <= 0.5),
    "Collapsed icons are centered",
  );
  await page.screenshot({ path: resolve(output, "sidebar-collapsed.png"), animations: "disabled" });

  await toggle.click();
  await system.waitFor({ state: "visible" });
  assert.equal(await system.getAttribute("aria-expanded"), "true");
  console.log("PASS expanded alignment, child indentation, collapsed alignment and centering, expand restore");
} finally {
  await browser.close();
}
