/**
 * 首页概览与系统管理页的渲染冒烟：默认管理员可见路径 + 无角色时的无权限态。
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { ToastProvider } from "@humansignal/ui";

// AsyncPage 在模块加载时读裸 `location`，本仓测试环境未定义。
globalThis.location ??= window.location;

const AuthProviderModule = await import("@humansignal/core/providers/AuthProvider");

const authState = {
  user: { id: 3, email: "admin@mzs.local", first_name: "王", last_name: "十九" },
  isLoading: false,
  refetch: () => undefined,
  update: async () => undefined,
  permissions: { can: () => true, canAny: () => true, canAll: () => true },
};

const I18nModule = await import("../../i18n");
/** 共享进程里跑多个测试文件：用完恢复初始 locale，避免污染原生英文断言。 */
const initialLocale = I18nModule.getLocale();

const renderPage = async (node: React.ReactNode) => {
  window.localStorage.setItem("mzs.api.mode", "mock");
  const { resetMock } = await import("../../api");
  resetMock();

  // jsdom 的 navigator.language 是 en-US；这里固定中文，断言与截图一致。
  const { setLocale } = await import("../../i18n");
  setLocale("zh-CN");

  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });

  return {
    queryClient,
    ...render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={["/"]}>
          <ToastProvider>{node}</ToastProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    ),
  };
};

describe("mzs pages", () => {
  beforeEach(() => {
    spyOn(AuthProviderModule, "useAuth").mockReturnValue(authState as never);
  });

  afterEach(() => {
    window.localStorage.removeItem("mzs.api.mode");
    I18nModule.setLocale(initialLocale);
  });

  it("renders the overview dashboard with four cards, recent projects and a 14 day trend", async () => {
    const { OverviewPage } = await import("../Home/OverviewPage");
    await renderPage(<OverviewPage onCreateProject={() => undefined} />);

    expect(await screen.findByTestId("mzs-overview")).toBeTruthy();
    expect(screen.getByTestId("mzs-recent-projects")).toBeTruthy();
    expect(screen.getByTestId("mzs-trend-chart")).toBeTruthy();
    expect(screen.getAllByTestId(/^mzs-trend-bar-/)).toHaveLength(14);
    expect(screen.getByTestId("mzs-create-project")).toBeTruthy();
    expect(screen.getByText(/^进行中 \d+ 个$/)).toBeTruthy();
    expect(screen.getByText(/仅统计平台托管文件，不含外部存储或链接/)).toBeTruthy();
    expect(screen.getByText("新项目 #45")).toBeTruthy();
  });

  it("hides the overview from an account without a role", async () => {
    const { OverviewPage } = await import("../Home/OverviewPage");
    const { setMockScenario } = await import("../../api");
    const { queryClient } = await renderPage(<OverviewPage onCreateProject={() => undefined} />);
    await screen.findByTestId("mzs-overview");

    setMockScenario("noaccess");
    queryClient.invalidateQueries({ queryKey: ["mzs"] });

    expect(await screen.findByTestId("mzs-no-permission")).toBeTruthy();
  });

  it("renders the standalone task center and guards read access", async () => {
    const { TaskCenterPage } = await import("../Tasks");
    const { setMockScenario } = await import("../../api");
    const { queryClient } = await renderPage(<TaskCenterPage />);
    expect(await screen.findByTestId("mzs-task-center")).toBeTruthy();

    setMockScenario("noaccess");
    queryClient.invalidateQueries({ queryKey: ["mzs"] });
    expect(await screen.findByTestId("mzs-no-permission")).toBeTruthy();
    expect(screen.queryByTestId("mzs-task-center")).toBeNull();
  });

  it("lists organization members and blocks the page without permission", async () => {
    const { SystemUsersPage } = await import("./SystemUsersPage");
    const { setMockScenario } = await import("../../api");
    const { queryClient } = await renderPage(<SystemUsersPage />);

    expect(await screen.findByTestId("mzs-users-table")).toBeTruthy();
    expect(screen.getByText("annotator.wang@mzs.local")).toBeTruthy();
    expect(screen.getByTestId("mzs-user-create")).toBeTruthy();
    const userFilters = await screen.findByRole("group", { name: "用户管理" });
    expect(userFilters.closest('[class*="ant-card"]')).not.toBeNull();
    expect(userFilters.closest('[class*="ant-card"]')).toContainElement(screen.getByTestId("mzs-users-table"));

    setMockScenario("annotator");
    queryClient.invalidateQueries({ queryKey: ["mzs"] });

    expect(await screen.findByTestId("mzs-no-permission")).toBeTruthy();
  });

  it("lists roles and menus for an administrator", async () => {
    const { SystemRolesPage } = await import("./SystemRolesPage");
    const { SystemMenusPage } = await import("./SystemMenusPage");

    const roles = await renderPage(<SystemRolesPage />);
    expect(await screen.findByTestId("mzs-roles-table")).toBeTruthy();
    expect(screen.getByText("任务管理员")).toBeTruthy();
    const roleFilters = await screen.findByRole("group", { name: "角色管理" });
    expect(roleFilters.closest('[class*="ant-card"]')).not.toBeNull();
    expect(roleFilters.closest('[class*="ant-card"]')).toContainElement(screen.getByTestId("mzs-roles-table"));
    roles.unmount();

    await renderPage(<SystemMenusPage />);
    expect(await screen.findByTestId("mzs-menus-table")).toBeTruthy();
    expect(screen.getByText("数据接入")).toBeTruthy();
    const menuFilters = await screen.findByRole("group", { name: "菜单管理" });
    expect(menuFilters.closest('[class*="ant-card"]')).not.toBeNull();
    expect(menuFilters.closest('[class*="ant-card"]')).toContainElement(screen.getByTestId("mzs-menus-table"));
  });
});
