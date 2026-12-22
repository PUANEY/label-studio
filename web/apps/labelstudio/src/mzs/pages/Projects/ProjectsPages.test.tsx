/**
 * 项目列表、两步新建与设置弹窗的渲染冒烟（mock 模式）。
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Router } from "react-router-dom";
import { createMemoryHistory } from "history";
import { ToastProvider } from "@humansignal/ui";

// AsyncPage 在模块加载时读裸 `location`，本仓测试环境未定义。
globalThis.location ??= window.location;

const AuthProviderModule = await import("@humansignal/core/providers/AuthProvider");
const I18nModule = await import("../../i18n");
/** 共享进程里跑多个测试文件：用完恢复初始 locale，避免污染原生英文断言。 */
const initialLocale = I18nModule.getLocale();
const ApiProviderModule = await import("../../../providers/ApiProvider");
const UIModule = await import("@humansignal/ui");
const { LEAVE_BLOCKER_KEY, leaveBlockerCallback } = await import("../../../components/LeaveBlocker/LeaveBlocker");

const productionProjectRoutes = async () => {
  const { Pages } = await import("../../../pages");
  const { pageSetToRoutes, resolveRoutes } = await import("../../../utils/routeHelpers");
  return resolveRoutes(
    pageSetToRoutes(
      Pages.filter((page) => page.path === "/projects"),
      { store: {} },
    ),
  );
};

const authState = {
  user: { id: 3, email: "admin@mzs.local", first_name: "王", last_name: "十九" },
  isLoading: false,
  refetch: () => undefined,
  update: async () => undefined,
  permissions: { can: () => true, canAny: () => true, canAll: () => true },
};

const renderPage = async (
  node: React.ReactNode,
  path = "/",
  mode = "mock",
  prepare?: (queryClient: QueryClient) => void,
  previousPath: string | null = "/",
) => {
  // setMode 同时重置模块级解析缓存：否则上一个用例解析出的 mock 会残留到 real 用例。
  const { resetMock, setMode } = await import("../../api");
  setMode(mode);
  resetMock();
  const { setLocale } = await import("../../i18n");
  setLocale("zh-CN");

  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  prepare?.(queryClient);
  const history = createMemoryHistory({
    initialEntries: previousPath === null ? [path] : [previousPath, path],
    initialIndex: previousPath === null ? 0 : 1,
    getUserConfirmation: (message, done) => {
      expect(message).toBe(LEAVE_BLOCKER_KEY);
      leaveBlockerCallback.current = done;
    },
  });
  return {
    queryClient,
    history,
    ...render(
      <QueryClientProvider client={queryClient}>
        <Router history={history}>
          <ToastProvider>{node}</ToastProvider>
        </Router>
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
    I18nModule.setLocale(initialLocale);
  });

  it("lists projects and opens the standalone settings page with five tabs", async () => {
    await renderPage(await productionProjectRoutes(), "/projects");

    expect(await screen.findByTestId("mzs-projects-table")).toBeTruthy();
    expect(screen.getByText("导入功能自动化测试")).toBeTruthy();
    expect(screen.getByTestId("mzs-projects-create")).toBeTruthy();

    await userEvent.click(screen.getByTestId("mzs-project-settings-44"));

    expect(await screen.findByTestId("mzs-project-settings")).toBeTruthy();
    for (const tab of ["general", "config", "interface", "prelabel", "danger"]) {
      expect(screen.getByTestId(`mzs-settings-tab-${tab}`)).toBeTruthy();
    }
    expect(screen.getByText("常规")).toBeTruthy();
    expect(screen.getByText("标注配置")).toBeTruthy();
    expect(screen.getByText("危险操作")).toBeTruthy();
    expect(screen.getByTestId("mzs-settings-general")).toBeTruthy();
  });

  it("returns to the filtered project list using the previous history entry", async () => {
    const { history } = await renderPage(await productionProjectRoutes(), "/projects?q=导入");
    await userEvent.click(await screen.findByTestId("mzs-project-settings-44"));
    await userEvent.click(await screen.findByTestId("mzs-settings-back"));

    expect(history.action).toBe("POP");
    expect(new URLSearchParams(history.location.search).get("q")).toBe("导入");
    expect(await screen.findByTestId("mzs-projects-search")).toHaveValue("导入");
  });

  it("returns to the previous data page and keeps its query", async () => {
    const { ProjectSettingsPage } = await import("./ProjectSettingsPage");
    const { Route } = await import("react-router-dom");
    const { history } = await renderPage(
      <Route path="/projects/:id/settings" component={ProjectSettingsPage} />,
      "/projects/44/settings",
      "mock",
      undefined,
      "/projects/44/data?tab=2",
    );
    await userEvent.click(await screen.findByTestId("mzs-settings-back"));
    expect(history.location).toMatchObject({ pathname: "/projects/44/data", search: "?tab=2" });
  });

  it("returns a direct entry without prior history to the project list after resolving the draft", async () => {
    const { history } = await renderPage(
      await productionProjectRoutes(),
      "/projects/44/settings",
      "mock",
      undefined,
      null,
    );
    await userEvent.type(await screen.findByTestId("mzs-settings-title"), " draft");
    await userEvent.click(screen.getByTestId("mzs-settings-back"));
    await userEvent.click(await screen.findByTestId("mzs-unsaved-discard"));

    expect(await screen.findByTestId("mzs-projects-table")).toBeTruthy();
    expect(history.location.pathname).toBe("/projects");
    expect(history.action).toBe("REPLACE");
  });

  it("blocks history back and push until the settings draft is resolved", async () => {
    const { history } = await renderPage(await productionProjectRoutes(), "/projects/44/settings");
    const title = await screen.findByTestId("mzs-settings-title");
    await userEvent.type(title, " draft");
    const unload = new Event("beforeunload", { cancelable: true });
    expect(window.dispatchEvent(unload)).toBe(false);

    await userEvent.click(screen.getByTestId("mzs-settings-back"));
    await userEvent.click(await screen.findByTestId("mzs-unsaved-keep"));
    expect(history.location.pathname).toBe("/projects/44/settings");
    expect(title).toHaveValue("导入功能自动化测试 draft");

    history.push("/projects");
    await userEvent.click(await screen.findByTestId("mzs-unsaved-discard"));
    expect(await screen.findByTestId("mzs-projects-table")).toBeTruthy();
    expect(history.location.pathname).toBe("/projects");
    expect(window.dispatchEvent(new Event("beforeunload", { cancelable: true }))).toBe(true);
  });

  it.each([
    "",
    "/storage?open=source",
    "/labeling",
    "/annotation",
    "/ml",
    "/predictions",
    "/webhooks",
    "/danger-zone",
  ])("gates the production settings route %s for a reader", async (suffix) => {
    const { mzsKeys } = await import("../../api/hooks");
    await renderPage(await productionProjectRoutes(), `/projects/44/settings${suffix}`, "real", (client) => {
      client.setQueryData(mzsKeys.access, { permissions: ["projects.view"] });
    });
    expect(await screen.findByTestId("mzs-no-permission")).toBeTruthy();
    expect(screen.queryByTestId("mzs-project-settings")).toBeNull();
  });

  it("walks the danger zone from preview to a maintenance job", async () => {
    await renderPage(await productionProjectRoutes(), "/projects/44/settings");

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

  it("deletes a project only after the typed name matches (AC-03-09)", async () => {
    const { ProjectsListPage } = await import("./ProjectsListPage");
    await renderPage(<ProjectsListPage />, "/projects");
    await screen.findByTestId("mzs-projects-table");

    await userEvent.click(screen.getByTestId("mzs-project-delete-44"));
    const confirm = await screen.findByTestId("mzs-project-delete-confirm");
    expect(confirm.hasAttribute("disabled")).toBe(true);

    // 错误名称：提示不一致，不能确认。
    const input = screen.getByTestId("mzs-project-delete-name");
    await userEvent.type(input, "错误名称");
    expect(screen.getByText("项目名称不一致")).toBeTruthy();
    expect(confirm.hasAttribute("disabled")).toBe(true);

    // 正确名称：mock 与后端一致，按 project_name 校验后删除。
    await userEvent.clear(input);
    await userEvent.type(input, "导入功能自动化测试");
    await waitFor(() => expect(confirm.hasAttribute("disabled")).toBe(false));
    await userEvent.click(confirm);
    await waitFor(() => expect(screen.queryByTestId("mzs-project-delete-44")).toBeNull());
  });

  it("sends the typed name to the native delete and keeps the dialog open on a mismatch", async () => {
    const calls: Array<[string, Record<string, unknown> | undefined]> = [];
    let outcome: unknown = {
      status: 409,
      error: "Conflict",
      response: { detail: "The project name does not match.", code: "PROJECT_NAME_MISMATCH" },
    };
    spyOn(ApiProviderModule, "useAPI").mockReturnValue({
      callApi: mock(async (name: string, options?: Record<string, unknown>) => {
        calls.push([name, options]);
        return outcome;
      }),
    } as never);
    // Radix Toast 在 happy-dom 里不渲染文本，直接记录 show 调用。
    const shown: Array<{ message: string; type?: string }> = [];
    const toastSpy = spyOn(UIModule, "useToast").mockReturnValue({
      show: mock((toast: { message: string; type?: string }) => {
        shown.push(toast);
        return "toast";
      }),
      dismiss: mock(() => undefined),
    } as never);
    const { ProjectsListPage } = await import("./ProjectsListPage");
    const { MOCK_ALL_PROJECTS } = await import("../../api/mock/seed");
    const { mzsKeys } = await import("../../api/hooks");
    await renderPage(<ProjectsListPage />, "/projects", "real", (client) => {
      // real 模式下没有后端：渲染前用种子数据填充权限与列表，且不重新拉取。
      client.setQueryDefaults(["mzs"], { staleTime: Number.POSITIVE_INFINITY, retry: false });
      client.setQueryData(mzsKeys.access, {
        organization_id: 1,
        user_id: 3,
        permissions: ["projects.view", "projects.change", "projects.delete"],
        menu_tree: [],
        access_version: 1,
      });
      client.setQueryData(mzsKeys.projects({ q: undefined, status: undefined, page: 1, page_size: 30 }), {
        count: MOCK_ALL_PROJECTS.length,
        results: MOCK_ALL_PROJECTS,
        next: null,
        previous: null,
      });
    });
    await screen.findByTestId("mzs-projects-table");

    await userEvent.click(screen.getByTestId("mzs-project-delete-44"));
    await userEvent.type(await screen.findByTestId("mzs-project-delete-name"), "导入功能自动化测试");
    const confirm = screen.getByTestId("mzs-project-delete-confirm");
    await waitFor(() => expect(confirm.hasAttribute("disabled")).toBe(false));

    // 后端拒绝（如弹窗打开后项目被改名）：不提示成功，弹窗保留并显示可翻译的错误。
    await userEvent.click(confirm);
    await waitFor(() => expect(shown).toHaveLength(1));
    expect(shown[0]).toEqual({ message: "项目名称不一致，请刷新后重新输入", type: "error" });
    expect(screen.getByTestId("mzs-project-delete-dialog")).toBeTruthy();
    expect(calls).toEqual([
      ["deleteProject", { params: { pk: 44 }, body: { project_name: "导入功能自动化测试" }, suppressError: true }],
    ]);

    outcome = { $meta: { ok: true } };
    await userEvent.click(confirm);
    await waitFor(() => expect(screen.queryByTestId("mzs-project-delete-dialog")).toBeNull());
    expect(calls).toHaveLength(2);
    expect(shown[1]).toEqual({ message: "已删除项目 导入功能自动化测试", type: "info" });
    toastSpy.mockRestore();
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
    expect(screen.getByText("图像分类")).toBeTruthy();
    expect(screen.queryByText("Image classification")).toBeNull();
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
