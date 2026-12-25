// Capture the 16 feature screenshots required by the client assessment points.
//
// Usage:
//   MZS_URL=http://127.0.0.1:8082 \
//   MZS_EMAIL=... MZS_PASSWORD=... \
//   PLAYWRIGHT_MODULE=/path/to/playwright-core/index.mjs \
//   CHROMIUM_PATH=/path/to/chrome \
//   MZS_OUTPUT=docs/maizhishu/screenshots \
//   node scripts/mzs/capture_screens.mjs
//
// Only reads pages and opens non-mutating dialogs; it does not submit forms or edit data.
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright-core");
const baseURL = process.env.MZS_URL || "http://127.0.0.1:8082";
const email = process.env.MZS_EMAIL;
const password = process.env.MZS_PASSWORD;
if (!email || !password) throw new Error("MZS_EMAIL and MZS_PASSWORD are required");
const projectId = Number(process.env.MZS_PROJECT_ID || "5");
const out = resolve(process.env.MZS_OUTPUT || "docs/maizhishu/screenshots");
await mkdir(out, { recursive: true });

const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH,
  headless: true,
});
const page = await browser.newPage({ baseURL, viewport: { width: 1440, height: 900 } });
page.setDefaultTimeout(12000);
const id = (name) => page.getByTestId(`mzs-${name}`);
const shot = async (name) => {
  await page.mouse.move(15, 770);
  await page.waitForTimeout(500);
  await page.screenshot({ path: resolve(out, `${name}.png`) });
  console.log("captured", name, page.url());
};

try {
  await page.goto("/user/login/", { waitUntil: "domcontentloaded" });
  await page.fill("#email", email);
  await page.fill("#password", password);
  await page.locator("button[type=submit]").click();
  await id("overview").waitFor({ state: "visible" });
  await page.waitForTimeout(800);
  await shot("01-home");

  await page.goto("/projects", { waitUntil: "domcontentloaded" });
  await id("projects-table").waitFor({ state: "visible" });
  await page.waitForTimeout(500);
  await shot("02-projects");

  await page.goto("/projects/create", { waitUntil: "domcontentloaded" });
  await id("create-project").waitFor({ state: "visible" });
  await page.waitForTimeout(500);
  await shot("03-create-project");

  await page.goto("/models", { waitUntil: "domcontentloaded" });
  await id("models-table").waitFor({ state: "visible" });
  await page.waitForTimeout(500);
  await shot("04-models");

  await page.goto(`/projects/${projectId}/settings`, { waitUntil: "domcontentloaded" });
  await id("project-settings").waitFor({ state: "visible" });
  await page.waitForTimeout(900);
  await shot("05-project-settings");

  await id("settings-tab-prelabel").click();
  await page.waitForTimeout(1200);
  await shot("06-prelabel-settings");

  await page.goto(`/projects/${projectId}/data`, { waitUntil: "domcontentloaded" });
  await id("dm-bar").waitFor({ state: "visible" });
  await page.waitForTimeout(1200);
  await shot("14-datamanager");

  await id("dm-prelabel").click();
  await id("prelabel-modal").waitFor({ state: "visible" });
  await page.waitForTimeout(900);
  await shot("07-prelabel-trigger");
  await page.keyboard.press("Escape").catch(() => {});
  await page.waitForTimeout(300);
  if (!(await id("prelabel-modal").isHidden().catch(() => true))) {
    await id("prelabel-modal").getByRole("button", { name: "取消", exact: true }).click().catch(() => {});
  }
  await page.waitForTimeout(300);

  await page.goto("/deliveries", { waitUntil: "domcontentloaded" });
  await id("deliveries-table").waitFor({ state: "visible" });
  await page.waitForTimeout(600);
  await shot("08-delivery-center");

  await page.goto("/", { waitUntil: "domcontentloaded" });
  await id("overview").waitFor({ state: "visible" });
  await id("task-center-trigger").click();
  await page.waitForTimeout(500);
  const allJobs = id("jobs-state-all");
  if (await allJobs.count()) await allJobs.click();
  await page.waitForTimeout(900);
  await shot("09-task-center");
  await page.mouse.click(500, 700);
  await page.keyboard.press("Escape").catch(() => {});
  await page.waitForTimeout(300);

  await page.goto("/system/users", { waitUntil: "domcontentloaded" });
  await id("users-table").waitFor({ state: "visible" });
  await page.waitForTimeout(500);
  await shot("10-system-users");

  await page.goto("/system/roles", { waitUntil: "domcontentloaded" });
  await id("roles-table").waitFor({ state: "visible" });
  await page.waitForTimeout(500);
  await shot("11-system-roles");

  const assign = page.locator('[data-testid^="mzs-role-assign-"]:not([disabled])').first();
  if (await assign.count()) {
    await assign.click();
    await id("permissions-drawer").waitFor({ state: "visible" });
    await page.waitForTimeout(700);
    await shot("12-role-permissions");
    await page.keyboard.press("Escape").catch(() => {});
    await page.waitForTimeout(300);
  } else {
    await shot("12-role-permissions");
  }

  await page.goto("/system/menus", { waitUntil: "domcontentloaded" });
  await id("menus-table").waitFor({ state: "visible" });
  await page.waitForTimeout(500);
  await shot("13-system-menus");

  // Open an already annotated task (id 48) so screenshot capture does not lock an
  // unlabeled task that is eligible for automatic acceptance.
  await page.goto(`/projects/${projectId}/data`, { waitUntil: "domcontentloaded" });
  await id("dm-bar").waitFor({ state: "visible" });
  await page.waitForTimeout(800);
  const edit = id("row-label-48");
  if (await edit.count()) {
    await edit.click();
  } else {
    await id("dm-start").click();
  }
  await page.waitForTimeout(3000);
  await shot("15-annotation-editor");
  await page.goto("/", { waitUntil: "domcontentloaded" });
  await id("overview").waitFor({ state: "visible" });

  await id("account-trigger").click();
  await page.waitForTimeout(600);
  await shot("16-account-theme-language");
} finally {
  await browser.close();
}
