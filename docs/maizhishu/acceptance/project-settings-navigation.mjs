// Run with authenticated Django and isolated administrator/reader fixture accounts.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright-core");
const {
  MZS_URL = "http://127.0.0.1:8097",
  MZS_ADMIN_EMAIL,
  MZS_ADMIN_PASSWORD,
  MZS_READER_EMAIL,
  MZS_READER_PASSWORD,
  MZS_PROJECT_ID = "1",
  CHROMIUM_PATH,
} = process.env;
assert(["127.0.0.1", "localhost"].includes(new URL(MZS_URL).hostname));
assert(MZS_ADMIN_EMAIL && MZS_ADMIN_PASSWORD && MZS_READER_EMAIL && MZS_READER_PASSWORD);
const output = resolve(process.env.MZS_OUTPUT || "mzs-results");
await mkdir(output, { recursive: true });

const project = `/projects/${MZS_PROJECT_ID}`;
const settings = `${project}/settings`;
const browser = await chromium.launch({ executablePath: CHROMIUM_PATH });
let passed = 0;
const pass = (name) => console.log(`PASS ${++passed} ${name}`);
const visit = async (page, url) => {
  assert.equal((await page.goto(url, { waitUntil: "domcontentloaded" })).status(), 200, url);
};
const signIn = async (email, password) => {
  const page = await browser.newPage({ baseURL: MZS_URL, viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(10000);
  await page.route("**/*", (request) =>
    new URL(request.request().url()).origin === new URL(MZS_URL).origin ? request.continue() : request.abort(),
  );
  await visit(page, "/user/login/");
  await page.locator("#email").fill(email);
  await page.locator("#password").fill(password);
  await page.locator('button[type="submit"]').click();
  await page.getByTestId("mzs-sidebar").waitFor();
  return page;
};
const capture = (page, name) => page.screenshot({ path: resolve(output, `${name}.png`), animations: "disabled" });
const openProjectList = async (page) => {
  await visit(page, "/");
  const group = page.getByTestId("mzs-nav-group-data");
  if ((await group.getAttribute("aria-expanded")) !== "true") await group.click();
  await page.getByTestId("mzs-nav-projects").click();
  await page.getByTestId("mzs-projects-table").waitFor();
};

try {
  const page = await signIn(MZS_ADMIN_EMAIL, MZS_ADMIN_PASSWORD);
  const id = (name) => page.getByTestId(`mzs-${name}`);
  await visit(page, settings);
  await id("settings-general").waitFor();
  assert.equal(await page.getByRole("tab").count(), 5);
  pass("standalone settings and five tabs");

  for (const [suffix, text] of [
    ["storage", "Cloud Storage"],
    ["labeling", "Preview"],
    ["annotation", "Annotation Settings"],
    ["ml", "Connect Model"],
    ["predictions", "No predictions uploaded yet"],
    ["webhooks", "Add Webhook"],
    ["danger-zone", "Reset Cache"],
  ]) {
    await visit(page, `${settings}/${suffix}`);
    await page.getByText(text, { exact: true }).last().waitFor();
    assert.equal(await id("project-settings").count(), 0);
    pass(`direct route ${suffix}`);
  }

  const sourceDialog = page.getByTestId("storage-form-modal");
  await visit(page, `${settings}/storage?open=source&context=keep#source`);
  await sourceDialog.waitFor();
  await page.waitForURL(`${settings}/storage?context=keep#source`);
  await capture(page, "storage-source-deep-link");
  pass("storage deep link opens source dialog and preserves query/hash");

  await visit(page, `${project}/data`);
  await id("dm-bar").waitFor();
  await page.evaluate(() => window.dataManager.invoke("settingsClicked"));
  await id("settings-general").waitFor();
  pass("legacy Data Manager settings event opens settings for an administrator");

  await visit(page, `${project}/data`);
  await page.getByTestId("dm-connect-source-storage-button").click();
  await sourceDialog.waitFor();
  await page.waitForURL(`${settings}/storage`);
  pass("Data Manager Connect Storage opens the source dialog");

  await openProjectList(page);
  await id(`project-settings-${MZS_PROJECT_ID}`).click();
  const input = id("settings-title");
  await input.waitFor();
  const initialTitle = await input.inputValue();
  const draft = `${initialTitle} 草稿`;
  await input.fill(draft);
  await page.evaluate(() => history.back());
  await id("unsaved-keep").click();
  await page.waitForURL(settings);
  assert.equal(await input.inputValue(), draft);
  pass("browser back prompts and Keep Editing retains the draft");

  const reload = page.waitForEvent("dialog");
  const reloadResult = page.reload({ waitUntil: "domcontentloaded" }).catch((error) => error);
  const unload = await reload;
  assert.equal(unload.type(), "beforeunload");
  await unload.dismiss();
  assert.equal(await input.inputValue(), draft);
  void reloadResult;
  pass("refresh prompts and cancel retains the draft");

  let rejectSave = true;
  await page.route(`**/api/projects/${MZS_PROJECT_ID}*`, async (request) => {
    if (rejectSave && request.request().method() === "PATCH") {
      await request.fulfill({ status: 400, json: { detail: "fixture save failure" } });
    } else {
      await request.fallback();
    }
  });
  await id("nav-home").click();
  await capture(page, "settings-unsaved-navigation");
  const failed = page.waitForResponse(
    (response) => response.status() === 400 && response.request().method() === "PATCH",
  );
  await id("unsaved-save").click();
  await failed;
  await id("unsaved-keep").waitFor();
  assert.equal(new URL(page.url()).pathname, settings);
  assert.equal(await input.inputValue(), draft);
  pass("failed Save and Leave retains the dialog and draft");

  rejectSave = false;
  await id("unsaved-save").click();
  await page.waitForURL("/");
  await id("overview").waitFor();
  await visit(page, settings);
  assert.equal(await input.inputValue(), draft);
  pass("successful Save and Leave follows sidebar navigation and persists the title");

  await input.fill(`${draft} 丢弃`);
  await id("settings-back").click();
  await id("unsaved-discard").click();
  await page.waitForURL("/projects");
  await visit(page, settings);
  await input.waitFor();
  assert.equal(await input.inputValue(), draft);
  pass("in-page back and Discard leave the saved title intact");

  const reader = await signIn(MZS_READER_EMAIL, MZS_READER_PASSWORD);
  await visit(reader, settings);
  await reader.getByTestId("mzs-no-permission").waitFor();
  await capture(reader, "settings-reader-denied");
  await visit(reader, `${settings}/storage?open=source`);
  await reader.getByTestId("mzs-no-permission").waitFor();
  assert.equal(await reader.getByRole("dialog").count(), 0);
  await openProjectList(reader);
  assert.equal(await reader.getByTestId(`mzs-project-settings-${MZS_PROJECT_ID}`).count(), 0);
  await visit(reader, `${project}/data`);
  await reader.getByTestId("mzs-dm-bar").waitFor();
  assert.equal(await reader.getByTestId("dm-connect-source-storage-button").count(), 0);
  await reader.evaluate(async () => {
    await window.dataManager.invoke("settingsClicked");
    await window.dataManager.invoke("openSourceStorageModal");
  });
  assert.equal(await reader.getByTestId("mzs-project-settings").count(), 0);
  assert.equal(new URL(reader.url()).pathname, `${project}/data`);
  pass("reader has no settings actions and legacy events cannot mount settings or storage dialogs");

  await page.route("**/api/mzs/v1/me/access*", (request) => request.abort());
  await visit(page, settings);
  await id("error-state").waitFor();
  assert.equal(await id("no-permission").count(), 0);
  pass("access network error has a distinct error state");
} finally {
  await browser.close();
}
