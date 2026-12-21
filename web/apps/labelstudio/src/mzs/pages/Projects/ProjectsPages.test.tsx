/**
 * 项目列表、两步新建与设置弹窗的渲染冒烟（mock 模式）。
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { ToastProvider } from "@humansignal/ui";

// AsyncPage 在模块加载时读裸 `location`，本仓测试环境未定义。
globalThis.location ??= window.location;

const AuthProviderModule = await import("@humansignal/core/providers/AuthProvider");
const ApiProviderModule = await import("../../../providers/ApiProvider");

const authState = {
  user: { id: 3, email: "admin@mzs.local", first_name: "王", last_name: "十九" },
  isLoading: false,
  refetch: () => undefined,
  update: async () => undefined,
  permissions: { can: () => true, canAny: () => true, canAll: () => true },
};

const renderPage = async (node: React.ReactNode, path = "/") => {
  window.localStorage.setItem("mzs.api.mode", "mock");
  const { resetMock } = await import("../../api");
  resetMock();
  const { setLocale } = await import("../../i18n");
  setLocale("zh-CN");

  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return {
    queryClient,
    ...render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={[path]}>
          <ToastProvider>{node}</ToastProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    ),
  };
};

describe("mzs project pages", () => {
  beforeEach(() => {
    spyOn(AuthProviderModule, "useAuth").mockReturnValue(authState as never);
    spyOn(ApiProviderModule, "useAPI").mockReturnValue({
      callApi: mock(async () => ({ $meta: { ok: true } })),
    } as never);
  });

  afterEach(() => {
    window.localStorage.removeItem("mzs.api.mode");
  });

  it("lists projects and opens the settings modal with five tabs", async () => {
    const { ProjectsListPage } = await import("./ProjectsListPage");
    await renderPage(<ProjectsListPage />, "/projects");

    expect(await screen.findByTestId("mzs-projects-table")).toBeTruthy();
    expect(screen.getByText("导入功能自动化测试")).toBeTruthy();
    expect(screen.getByTestId("mzs-projects-create")).toBeTruthy();

    await userEvent.click(screen.getByTestId("mzs-project-settings-44"));

    expect(await screen.findByTestId("mzs-project-settings")).toBeTruthy();
    for (const tab of ["general", "config", "interface", "prelabel", "danger"]) {
      expect(screen.getByTestId(`mzs-settings-tab-${tab}`)).toBeTruthy();
    }
    expect(screen.getByTestId("mzs-settings-general")).toBeTruthy();
  });

  it("walks the danger zone from preview to a maintenance job", async () => {
    const { ProjectsListPage } = await import("./ProjectsListPage");
    await renderPage(<ProjectsListPage />, "/projects");
    await screen.findByTestId("mzs-projects-table");

    await userEvent.click(screen.getByTestId("mzs-project-settings-44"));
    await userEvent.click(await screen.findByTestId("mzs-settings-tab-danger"));
    await userEvent.click(await screen.findByTestId("mzs-danger-preview-tasks"));

    expect(await screen.findByTestId("mzs-danger-dialog")).toBeTruthy();
    const submit = screen.getByTestId("mzs-danger-submit");
    expect(submit.hasAttribute("disabled")).toBe(true);

    await userEvent.type(screen.getByTestId("mzs-danger-name"), "导入功能自动化测试");
    await waitFor(() => expect(screen.getByTestId("mzs-danger-submit").hasAttribute("disabled")).toBe(false));

    await userEvent.click(screen.getByTestId("mzs-danger-submit"));
    expect(await screen.findByTestId("mzs-danger-job")).toBeTruthy();
  });

  it("keeps the two-step form input and guards unsaved navigation", async () => {
    const { CreateProjectPage } = await import("./CreateProjectPage");
    await renderPage(<CreateProjectPage />, "/projects/create");

    // 第 1 步：未填名称不能进入下一步，错误可见且输入不丢。
    await userEvent.click(screen.getByTestId("mzs-create-next"));
    expect(screen.getByText("请填写项目名称")).toBeTruthy();

    await userEvent.type(screen.getByTestId("mzs-create-title"), "两步新建冒烟");
    await userEvent.click(screen.getByTestId("mzs-create-next"));

    // 第 2 步：模板与配置预览。
    expect(await screen.findByTestId("mzs-create-config")).toBeTruthy();
    expect(screen.getByTestId("mzs-create-preview").textContent).toContain("是");

    // M1：预标注开关锁定为关闭。
    await userEvent.click(screen.getByTestId("mzs-create-prev"));
    const toggle = screen.getByLabelText("开启智能预标注");
    expect(toggle.hasAttribute("disabled")).toBe(true);

    // 有未保存输入时返回需要确认。
    await userEvent.click(screen.getByTestId("mzs-create-back"));
    expect(await screen.findByTestId("mzs-create-discard")).toBeTruthy();
  });
});
