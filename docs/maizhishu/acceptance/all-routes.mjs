// Run against a local, disposable Chinese demo workspace. See the evidence README.
import assert from "node:assert/strict";
import { resolve } from "node:path";
import { mkdir } from "node:fs/promises";
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright-core");
const { MZS_EMAIL, MZS_PASSWORD, CHROMIUM_PATH, MZS_URL = "http://127.0.0.1:8082" } = process.env;
assert(MZS_EMAIL && MZS_PASSWORD && ["127.0.0.1", "localhost"].includes(new URL(MZS_URL).hostname));
const output = resolve(process.env.MZS_OUTPUT || "mzs-results");
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ executablePath: CHROMIUM_PATH, headless: true });
const failures = [];
let passed = 0;
try {
  const p = await browser.newPage({ baseURL: MZS_URL, viewport: { width: 1440, height: 900 } });
  p.setDefaultTimeout(4500);
  const id = (s) => p.getByTestId(`mzs-${s}`);
  const text = (s) => p.getByText(s, { exact: true }).first();
  const show = (l) => l.waitFor({ state: "visible" });
  const hide = (l) => l.waitFor({ state: "hidden" });
  const click = async (l) => {
    await show(l);
    await l.click({ clickCount: 1 });
  };
  const goto = async (route) => {
    await p.goto(route, { waitUntil: "domcontentloaded", timeout: 15000 });
    await show(id("sidebar"));
  };
  const capture = async (name) => {
    await p.mouse.move(15, 770);
    await p.waitForTimeout(300);
    await p.screenshot({ path: resolve(output, `${name}.png`) });
  };
  async function test(name, fn) {
    try {
      await fn();
      assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      passed++;
      console.log("PASS", name);
    } catch (e) {
      failures.push(name);
      console.error("FAIL", name, p.url().split("?")[0], e.message.slice(0, 320));
    }
  }
  p.on("pageerror", (e) => {
    failures.push("pageerror");
    console.error("PAGEERROR", e.stack ?? e.message);
  });
  await p.goto("/user/login/", { waitUntil: "domcontentloaded", timeout: 15000 });
  assert.equal(await p.title(), "登录 | 迈智数");
  await capture("login");
  await p.setViewportSize({ width: 1920, height: 1080 });
  await capture("verify-login");
  await p.setViewportSize({ width: 1440, height: 900 });
  await click(text("忘记密码？"));
  await show(text("发送重置链接"));
  assert.equal(new URL(p.url()).pathname, "/password-reset/");
  assert(await p.locator('input[type="email"]').isVisible());
  assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await capture("password-reset");
  await click(text("返回登录"));
  await p.fill("#email", MZS_EMAIL);
  await p.fill("#password", MZS_PASSWORD);
  await click(p.locator("button[type=submit]"));
  await show(id("overview"));
  const expectTitle = (pattern) => p.waitForFunction((source) => new RegExp(source).test(document.title), pattern.source);
  await expectTitle(/^首页 \| 迈智数$/);
  const projectResponse = await p.request.get("/api/mzs/v1/projects/1");
  assert(projectResponse.ok(), `Unable to load project 1: HTTP ${projectResponse.status()}`);
  const { project: { title: projectTitle } = {} } = await projectResponse.json();
  assert(typeof projectTitle === "string" && projectTitle.length > 0, "Project 1 has no title");
  const titlePattern = projectTitle.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const sampleText = process.env.MZS_SAMPLE_TEXT || "示例文本 1";
  const project = () => id("project-enter-1");
  await test("home-project-data-home", async () => {
    await click(id("nav-group-data"));
    await click(id("nav-projects"));
    await show(project());
    await click(project());
    await show(id("dm-bar"));
    await show(text(sampleText));
    await expectTitle(new RegExp(`^${titlePattern} \\| 数据管理 \\| 迈智数$`));
    await capture("verify-project-enter");
    await click(id("nav-home"));
    await show(id("overview"));
    assert.equal(new URL(p.url()).pathname, "/");
    await capture("verify-project-home");
    await p.goBack();
    await show(id("dm-bar"));
    await expectTitle(new RegExp(`^${titlePattern} \\| 数据管理 \\| 迈智数$`));
  });
  await test("single-click-fast-return", async () => {
    for (let attempt = 0; attempt < 3; attempt++) {
      await goto("/projects");
      await click(project());
      await show(id("dm-bar"));
      await click(id("nav-home"));
      await show(id("overview"));
      await p.waitForTimeout(700);
      await show(id("overview"));
    }
  });
  await test("sidebar-collapse-and-restore", async () => {
    await goto("/");
    await click(id("sidebar-toggle"));
    await hide(id("nav-group-system"));
    await click(id("sidebar-toggle"));
    await show(id("nav-group-system"));
  });
  for (const [group, link, table] of [
    ["model_management", "models", "models"],
    ["delivery_management", "deliveries", "deliveries"],
    ["system", "system_users", "users"],
    ["system", "system_roles", "roles"],
    ["system", "system_menus", "menus"],
  ])
    await test(`nav-${link}`, async () => {
      await goto("/");
      await click(id(`nav-group-${group}`));
      await click(id(`nav-${link}`));
      await show(id(`${table}-table`));
    });
  for (const [route, kind] of [
    ["/models", "model"],
    ["/deliveries", "delivery"],
    ["/system/users", "user"],
    ["/system/roles", "role"],
    ["/system/menus", "menu"],
  ])
    await test(`${kind}-dialog-cancel`, async () => {
      await goto(route);
      await click(id(`${kind}-create`));
      const modal = id(`${kind}-modal`);
      await show(modal);
      await click(modal.getByText("取消", { exact: true }));
      await hide(modal);
    });
  await test("permissions-expand-cancel", async () => {
    await goto("/system/roles");
    await click(id("role-assign-manager"));
    const d = p.getByRole("dialog");
    await show(id("perm-save"));
    const toggle = d.locator("button[aria-expanded=true]").first();
    await click(toggle);
    await show(d.locator("button[aria-expanded=false]").first());
    await click(d.getByText("取消", { exact: true }));
    await hide(d);
  });
  await test("delivery-filter", async () => {
    await goto("/deliveries");
    await click(id("delivery-status-filter"));
    await click(p.getByRole("option").nth(1));
    await hide(p.getByRole("option").first());
    await click(id("delivery-refresh"));
    await show(id("deliveries-table"));
  });
  await test("jobs-filter-refresh", async () => {
    await goto("/");
    await click(id("task-center-trigger"));
    await click(id("jobs-state-active"));
    await click(id("jobs-kind-delivery"));
    assert.equal(await id("jobs-kind-delivery").getAttribute("aria-pressed"), "true");
    await click(id("jobs-refresh"));
    await p.mouse.click(500, 600);
    await hide(id("task-center"));
  });
  await test("project-search-pagination", async () => {
    await goto("/projects");
    await id("projects-search").fill("mzs-nonexistent-xyz");
    await hide(project());
    await id("projects-search").fill("");
    await show(project());
    await click(id("page-size"));
    await click(p.getByRole("option").first());
    await show(text("10 条/页"));
    assert(await id("page-next").isDisabled());
  });
  await test("project-create-validation", async () => {
    await goto("/projects");
    await click(id("projects-create"));
    await click(id("create-next"));
    await show(id("create-title"));
    await id("create-title").fill("临时校验，不提交");
    await click(id("create-next"));
    await show(id("create-config"));
    await capture("create-config");
    await click(id("create-prev"));
    await show(id("create-title"));
  });
  await test("settings-config-validate", async () => {
    await goto("/projects");
    await click(id("project-settings-1"));
    await expectTitle(new RegExp(`^${titlePattern} - 设置 \\| 迈智数$`));
    await click(id("settings-tab-config"));
    assert.match(await id("settings-config-editor").inputValue(), /<View/);
    await click(id("settings-config-validate"));
    await show(id("settings-config").getByRole("status"));
    await capture("settings-config");
  });
  await test("settings-unsaved-cancel", async () => {
    await goto("/projects");
    await click(id("project-settings-1"));
    await id("settings-title").fill("未保存");
    await click(id("settings-tab-prelabel"));
    await show(id("settings-unsaved"));
    await p.keyboard.press("Escape");
    await hide(id("settings-unsaved"));
    assert.equal(await id("settings-title").inputValue(), "未保存");
  });
  await test("dm-quick-filter", async () => {
    await goto("/projects/1/data");
    await show(text(sampleText));
    await click(id("dm-filter-labeled"));
    await hide(text(sampleText));
    await click(id("dm-filter-all"));
    await show(text(sampleText));
  });
  await test("prelabel-disabled-cancel", async () => {
    await goto("/projects/1/data");
    await show(text(sampleText));
    await click(id("dm-prelabel"));
    await show(id("prelabel-submit"));
    assert(await id("prelabel-submit").isDisabled());
    await click(id("prelabel-modal").getByText("取消", { exact: true }));
    await hide(id("prelabel-modal"));
  });
  await test("editor-return-without-submit", async () => {
    await goto("/projects/1/data");
    await show(text(sampleText));
    await click(id("dm-start"));
    await show(id("focus"));
    await show(text("提交"));
    await click(text("返回列表"));
    await show(id("dm-bar"));
    await show(text(sampleText));
  });
  for (const [section, label] of [
    ["personal-info", "上传头像"],
    ["hotkeys", "提交当前标注"],
    ["email-preferences", "邮件偏好"],
    ["membership-info", "我的角色"],
    ["personal-access-token", "创建新令牌"],
  ])
    await test(`account-${section}`, async () => {
      const path = `/user/account/${section}`;
      await goto(path);
      await show(text(label));
      assert.equal(new URL(p.url()).pathname, path);
      if (section !== "personal-access-token") return;
      // Repeat a full navigation with user permissions arriving late. Keep the real response.
      const userRequest = /\/api\/current-user\/whoami\/?(?:\?.*)?$/;
      let delayed = false;
      await p.route(userRequest, async (route) => {
        await new Promise((resolve) => setTimeout(resolve, 750));
        delayed = true;
        await route.continue();
      });
      try {
        await goto(path);
        await show(text(label));
        assert(delayed);
        await p.locator("button:enabled").filter({ hasText: label }).waitFor();
        await p.mouse.move(15, 770);
        await p.waitForTimeout(350);
        assert.equal(new URL(p.url()).pathname, path);
        await p.screenshot({
          path: resolve(output, "account-personal-access-token.png"),
          mask: [p.locator("input,pre,code")],
        });
      } finally {
        await p.unroute(userRequest);
      }
    });
  await test("language-round-trip", async () => {
    await goto("/user/account/hotkeys");
    await show(text("提交当前标注"));
    try {
      await click(id("account-trigger"));
      await click(id("account-language"));
      await click(id("locale-en-US"));
      await show(text("Submit Annotation"));
      await show(text("Annotation Actions"));
      await show(text("Account defaults (all projects)"));
      await expectTitle(/^Hotkeys \| My Account \| 迈智数$/);
      await capture("verify-account-en");
    } finally {
      if (!(await id("account-language").isVisible())) {
        await click(id("account-trigger"));
      }
      await click(id("account-language"));
      await click(id("locale-zh-CN"));
      await show(text("提交当前标注"));
      await show(text("账号默认值（所有项目）"));
    }
  });
} finally {
  await browser.close();
}
console.log({ passed, failures });
if (failures.length) process.exitCode = 1;
