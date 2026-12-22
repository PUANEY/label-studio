// Run against an isolated, seeded Django candidate. Use a separate context for the read-only account.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright-core");
const { MZS_URL, MZS_EMAIL, MZS_PASSWORD, MZS_READER_EMAIL, MZS_READER_PASSWORD, CHROMIUM_PATH } = process.env;
assert(MZS_URL && ["127.0.0.1", "localhost"].includes(new URL(MZS_URL).hostname));
assert(MZS_EMAIL && MZS_PASSWORD && MZS_READER_EMAIL && MZS_READER_PASSWORD);
const output = resolve(process.env.MZS_OUTPUT || "mzs-results");
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ executablePath: CHROMIUM_PATH });
const login = async (email, password, baseURL = MZS_URL) => {
  const page = await browser.newPage({ baseURL, viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(8000);
  await page.goto("/user/login/");
  await page.locator("#email").fill(email);
  await page.locator("#password").fill(password);
  await page.locator('button[type="submit"]').click();
  await page.getByTestId("mzs-sidebar").waitFor();
  return page;
};
const screenshot = (page, name) => page.screenshot({ path: resolve(output, `${name}.png`), animations: "disabled" });

try {
  const admin = await login(MZS_EMAIL, MZS_PASSWORD);
  await admin.getByText(/^进行中 \d+ 个$/).waitFor();
  await admin.getByText(/仅统计平台托管文件，不含外部存储或链接/).waitFor();
  await screenshot(admin, "home");
  console.log("PASS home statistics labels");

  await admin.goto("/tasks");
  await admin.getByTestId("mzs-task-center-page").waitFor();
  await admin.getByText("离线生成", { exact: true }).first().waitFor();
  assert.doesNotMatch(await admin.getByTestId("mzs-task-center").innerText(), /mzs\.jobs\.phase\./);
  await screenshot(admin, "tasks");
  console.log("PASS direct task center route and phase labels");

  const deliveries = await admin.request.get("/api/mzs/v1/deliveries");
  assert(deliveries.ok(), `Unable to load deliveries: HTTP ${deliveries.status()}`);
  const { results } = await deliveries.json();
  const manifestNames = new Map(results.filter((item) => item.manifest).map((item) => [item.number, item.manifest.filename]));
  for (const width of [1024, 1280, 1440]) {
    await admin.setViewportSize({ width, height: 900 });
    await admin.goto("/deliveries");
    const manifests = admin.getByTestId(/^mzs-delivery-manifest-/);
    await manifests.last().waitFor();
    assert(await admin.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    assert.equal(await manifests.count(), 4);
    await screenshot(admin, `deliveries-${width}`);
    for (const manifest of await manifests.all()) {
      const number = (await manifest.getAttribute("data-testid")).slice("mzs-delivery-manifest-".length);
      const download = admin.waitForEvent("download");
      await manifest.click();
      assert.equal((await download).suggestedFilename(), manifestNames.get(number));
      assert.equal(await admin.getByRole("dialog").count(), 0);
    }
    console.log(`PASS deliveries at ${width}px, no page overflow and all four manifests match their rows`);
  }

  const progressProject = process.env.MZS_PROGRESS_PROJECT || "1";
  await admin.goto(`/projects/${progressProject}/data`);
  const stats = admin.getByTestId("mzs-dm-stats");
  await stats.getByText(/10\s*\/\s*18/).waitFor();
  await screenshot(admin, "project-progress");
  console.log("PASS project-wide task progress 10/18");

  for (const [path, label] of [
    ["storage", /源存储/],
    ["labeling", /使用标签配置标注界面|浏览模板/],
    ["annotation", /标注界面|显示标注/],
    ["ml", /添加模型|连接模型/],
    ["predictions", /预测/],
    ["webhooks", /添加 Webhook|创建 Webhook|暂无 Webhook/],
    ["danger-zone", /删除项目/],
  ]) {
    await admin.goto(`/projects/1/settings/${path}`);
    await admin.locator("main").getByText(label).filter({ visible: true }).first().waitFor();
    await screenshot(admin, `settings-${path}`);
    console.log(`PASS Chinese settings ${path}`);
  }
  await admin.goto("/projects/1/settings/storage?open=source&from=qa#keep");
  await admin.getByRole("dialog").getByText(/连接源存储|添加源存储/).first().waitFor();
  assert.match(admin.url(), /\?from=qa#keep$/);
  await screenshot(admin, "settings-storage-source");
  console.log("PASS Chinese source dialog and deep-link parameters");

  const readerURL = process.env.MZS_READER_URL || MZS_URL;
  assert(["127.0.0.1", "localhost"].includes(new URL(readerURL).hostname));
  const reader = await login(MZS_READER_EMAIL, MZS_READER_PASSWORD, readerURL);
  const writes = [];
  const errors = [];
  const watchedWrites = /\/api\/(?:dm\/views|projects\/\d+\/sample-task)(?:\/|$)/;
  reader.on("request", (request) => {
    if (request.method() === "POST" && watchedWrites.test(new URL(request.url()).pathname)) writes.push(request.url());
  });
  reader.on("pageerror", (error) => errors.push(error.message));
  // Project 3 must have no saved views before running this case.
  await reader.goto("/projects/3/data");
  await reader.getByText("社区门诊｜来访咨询分流", { exact: true }).first().waitFor();
  await reader.locator('[data-testid="mzs-dm-stats"]').getByText(/0\s*\/\s*12/).waitFor();
  await screenshot(reader, "reader-project-data");
  await reader.goto("/projects/1/settings/labeling");
  await reader.getByTestId("mzs-no-permission").waitFor();
  await screenshot(reader, "reader-settings-denied");
  assert.deepEqual(writes, []);
  assert.deepEqual(errors, []);
  console.log("PASS read-only navigation, zero watched POST requests and no page errors");
} finally {
  await browser.close();
}
