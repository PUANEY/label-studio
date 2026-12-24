/**
 * 全局壳冒烟测试：菜单来自 /me/access、账号菜单可打开、语言切换即时生效、无角色时菜单为空。
 * 渲染真实的 MzsShell + 真实 provider 链；只 mock 认证与页面路由表（避免拉起整套页面模块）。
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { ToastProvider } from "@humansignal/ui";

// AsyncPage 在模块加载时读裸 `location`，本仓测试环境未定义（与现有页面测试一致的处理）。
globalThis.location ??= window.location;
globalThis.ShadowRoot ??= window.ShadowRoot;

const AuthProviderModule = await import("@humansignal/core/providers/AuthProvider");

const authState = {
  user: { id: 3, email: "admin@mzs.local", first_name: "王", last_name: "十九" },
  isLoading: false,
  refetch: () => undefined,
  update: async () => undefined,
  permissions: { can: () => true, canAny: () => true, canAll: () => true },
};

import type { Job } from "../types";

const I18nModule = await import("../i18n");
/** 共享进程里跑多个测试文件：壳会把账户偏好写进全局 locale，用完恢复初始值。 */
const initialLocale = I18nModule.getLocale();

const renderShell = async (options: { staleTime?: number } = {}) => {
  window.localStorage.setItem("mzs.api.mode", "mock");

  const { MzsShell } = await import("./MzsShell");
  const { resetMock } = await import("../api");
  const { AppStoreProvider } = await import("../../providers/AppStoreProvider");
  const { ConfigProvider } = await import("../../providers/ConfigProvider");
  const { RoutesProvider } = await import("../../providers/RoutesProvider");

  resetMock();

  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, ...options } } });

  const result = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/"]}>
        <ToastProvider>
          <AppStoreProvider>
            <ConfigProvider>
              <RoutesProvider>
                <MzsShell>
                  <div data-testid="page-content">content</div>
                </MzsShell>
              </RoutesProvider>
            </ConfigProvider>
          </AppStoreProvider>
        </ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );

  return { ...result, queryClient };
};

describe("MzsShell", () => {
  beforeEach(() => {
    spyOn(AuthProviderModule, "useAuth").mockReturnValue(authState as never);
  });

  afterEach(() => {
    window.localStorage.removeItem("mzs.api.mode");
    I18nModule.setLocale(initialLocale);
  });

  it("renders the menu from /me/access and the account menu", async () => {
    await renderShell();

    expect(await screen.findByTestId("mzs-nav-home")).toBeTruthy();
    expect(screen.getByTestId("mzs-nav-group-system")).toBeTruthy();
    expect(screen.getByTestId("page-content")).toBeTruthy();
    expect(screen.getByTestId("mzs-account-trigger")).toBeTruthy();

    // 目录默认折叠；展开后已接通的页面渲染为站内链接。
    await userEvent.click(screen.getByTestId("mzs-nav-group-delivery_management"));
    expect(screen.getByTestId("mzs-nav-deliveries").getAttribute("aria-disabled")).toBeNull();
    expect(screen.getByTestId("mzs-nav-deliveries").getAttribute("href")).toBe("/deliveries");
  });

  it("keeps the route content mounted when collapsing the navigation", async () => {
    await renderShell();
    await screen.findByTestId("mzs-nav-home");
    const content = screen.getByTestId("page-content");
    await userEvent.click(screen.getByTestId("mzs-sidebar-toggle"));
    expect(screen.getByTestId("page-content")).toBe(content);
    expect(screen.getByTestId("mzs-nav-home").getAttribute("aria-current")).toBe("page");
    await userEvent.click(screen.getByTestId("mzs-sidebar-toggle"));
    expect(screen.getByTestId("page-content")).toBe(content);
  });

  it("switches the interface language from the account menu", async () => {
    const user = userEvent.setup();
    await renderShell();
    await screen.findByTestId("mzs-nav-home");

    await user.click(screen.getByTestId("mzs-account-trigger"));
    await user.click(await screen.findByTestId("mzs-account-language"));
    await user.click(await screen.findByTestId("mzs-locale-en-US"));

    await waitFor(() => {
      expect(screen.getByTestId("mzs-nav-home").textContent).toContain("Home");
    });
  });

  it("localizes task phases and known errors while handling empty and new backend values", async () => {
    const { queryClient } = await renderShell({ staleTime: Number.POSITIVE_INFINITY });
    const { mzsKeys } = await import("../api/hooks");
    const job = (number: string, phase: string, error_code?: string): Job => ({
      id: number,
      number,
      kind: "prelabel",
      project_id: null,
      title: number,
      state: error_code ? "failed" : "queued",
      progress: { total: 1, processed: 0, succeeded: 0, failed: 0, skipped: 0, phase },
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
      version: 1,
      allowed_actions: [],
      error_code,
    });
    const results = [
      job("offline", "offline_generate"),
      job("blank", "", "ENDPOINT_NOT_ALLOWED"),
      job("future", "new_phase", "NEW_JOB_ERROR"),
    ];
    queryClient.setQueryData(mzsKeys.jobs({ page_size: 50 }), { count: results.length, results });

    await userEvent.click(await screen.findByTestId("mzs-task-center-trigger"));
    expect((await screen.findByTestId("mzs-job-offline")).textContent).toContain("离线生成");
    const blank = screen.getByTestId("mzs-job-blank");
    expect(blank.textContent).toContain("推理服务地址未获准 · 错误码 ENDPOINT_NOT_ALLOWED");
    expect(blank.textContent).not.toContain("mzs.jobs.phase.");
    expect(screen.getByTestId("mzs-job-future").textContent).toContain("未知阶段 · 错误码 NEW_JOB_ERROR");

    I18nModule.setLocale("en-US");
    expect(await screen.findByText("Offline generation")).toBeTruthy();
    expect(blank.textContent).toContain("Inference service address is not approved · Error code ENDPOINT_NOT_ALLOWED");
  });

  it("warns when a later access refresh removes a permission", async () => {
    const { queryClient } = await renderShell();
    await screen.findByTestId("mzs-nav-home");
    const { mzsKeys } = await import("../api/hooks");
    const current = queryClient.getQueryData<{ permissions: string[] }>(mzsKeys.access);
    expect(current).toBeTruthy();
    queryClient.setQueryData(mzsKeys.access, {
      ...current,
      permissions: (current?.permissions ?? []).filter((permission) => permission !== "system.users.manage"),
    });
    expect((await screen.findByTestId("mzs-access-revoked")).textContent).toMatch(
      /权限已被收回|permissions were removed/,
    );
  });

  it("shows an empty menu when the account has no role", async () => {
    const { queryClient } = await renderShell();
    await screen.findByTestId("mzs-nav-home");

    const { setMockScenario } = await import("../api");
    setMockScenario("noaccess");
    queryClient.invalidateQueries({ queryKey: ["mzs"] });

    expect(await screen.findByTestId("mzs-nav-empty")).toBeTruthy();
    expect(screen.queryByTestId("mzs-nav-home")).toBeNull();
  });
});
