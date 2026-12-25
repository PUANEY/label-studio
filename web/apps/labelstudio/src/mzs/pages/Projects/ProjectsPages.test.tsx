/**
 * 项目列表、两步新建与设置弹窗的渲染冒烟（mock 模式）。
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Router } from "react-router-dom";
import { createMemoryHistory } from "history";
import { MzsAntProvider } from "../../ui/theme";

// AsyncPage 在模块加载时读裸 `location`，本仓测试环境未定义。
globalThis.location ??= window.location;
globalThis.ShadowRoot ??= window.ShadowRoot;
globalThis.HTMLBodyElement ??= window.HTMLBodyElement;
globalThis.HTMLHtmlElement ??= window.HTMLHtmlElement;

const AuthProviderModule = await import("@humansignal/core/providers/AuthProvider");
const I18nModule = await import("../../i18n");
/** 共享进程里跑多个测试文件：用完恢复初始 locale，避免污染原生英文断言。 */
const initialLocale = I18nModule.getLocale();
const initialPageTitle = window.APP_SETTINGS.page_title;
const ApiProviderModule = await import("../../../providers/ApiProvider");
const { ProjectContext } = await import("../../../providers/ProjectProvider");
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
          <MzsAntProvider>{node}</MzsAntProvider>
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
    window.sessionStorage.clear();
    I18nModule.setLocale(initialLocale);
    window.APP_SETTINGS.page_title = initialPageTitle;
  });

  it("opens the five-tab settings modal from the project list", async () => {
    window.APP_SETTINGS.page_title = "迈智数";
    const { history } = await renderPage(await productionProjectRoutes(), "/projects");

    expect(await screen.findByTestId("mzs-projects-table")).toBeTruthy();
    expect(await screen.findByText("导入功能自动化测试")).toBeTruthy();
    expect(screen.getByTestId("mzs-projects-create")).toBeTruthy();

    await userEvent.click(screen.getByTestId("mzs-project-settings-44"));

    expect(history.location.pathname).toBe("/projects");
    expect(new URLSearchParams(history.location.search).get("settingsProjectId")).toBe("44");
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(screen.getByTestId("mzs-project-settings-page")).toBeTruthy();
    expect(await screen.findByTestId("mzs-project-settings")).toBeTruthy();
    for (const tab of ["general", "config", "interface", "prelabel", "danger"]) {
      expect(screen.getByTestId(`mzs-settings-tab-${tab}`)).toBeTruthy();
    }
    expect(screen.getByText("常规")).toBeTruthy();
    expect(screen.getByText("标注配置")).toBeTruthy();
    expect(screen.getByText("危险操作")).toBeTruthy();
    expect(screen.getByTestId("mzs-settings-general")).toBeTruthy();
  });

  it("keeps project creation prelabeling disabled and explains M1 unavailability", async () => {
    const { CreateProjectPage } = await import("./CreateProjectPage");
    await renderPage(<CreateProjectPage />, "/projects/create");
    const toggle = screen.getByRole("switch", { name: "开启智能预标注" });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(toggle).toBeDisabled();
    expect(screen.getByText("M1 阶段暂不可用")).toBeTruthy();
  });

  it("returns to the project list using the previous history entry", async () => {
    const { history } = await renderPage(await productionProjectRoutes(), "/projects?q=导入");
    await userEvent.click(await screen.findByTestId("mzs-project-settings-44"));
    await userEvent.click(await screen.findByTestId("mzs-settings-close"));

    expect(history.action).toBe("POP");
    expect(history.location.pathname).toBe("/projects");
  });

  it("returns from the settings page while preserving project-list search", async () => {
    const { history } = await renderPage(
      await productionProjectRoutes(),
      "/projects/44/settings?q=导入&page=2&page_size=1#list",
      "mock",
      undefined,
      "/projects?q=导入&page=2&page_size=1#list",
    );
    expect(await screen.findByTestId("mzs-settings-general")).toBeTruthy();
    await userEvent.click(screen.getByTestId("mzs-settings-close"));
    expect(history.action).toBe("POP");
    expect(history.location.hash).toBe("#list");
    expect(new URLSearchParams(history.location.search).get("q")).toBe("导入");
  });

  it("filters projects by actual title matches and restores results when search is cleared", async () => {
    const { history } = await renderPage(await productionProjectRoutes(), "/projects");
    const search = await screen.findByTestId("mzs-projects-search");

    expect(await screen.findByTestId("mzs-project-enter-44")).toBeTruthy();
    await userEvent.type(search, "工业设备");

    expect(new URLSearchParams(history.location.search).get("q")).toBe("工业设备");
    expect(await screen.findByTestId("mzs-project-enter-43")).toBeTruthy();
    await waitFor(() => expect(screen.queryByTestId("mzs-project-enter-44")).toBeNull());
    expect(screen.getByTestId("mzs-projects-total").textContent).toContain("1");

    await userEvent.clear(search);
    expect(await screen.findByTestId("mzs-project-enter-44")).toBeTruthy();
    expect(screen.getByTestId("mzs-project-enter-43")).toBeTruthy();
  });

  it("filters each project status and renders the API progress counters clearly", async () => {
    const { history } = await renderPage(await productionProjectRoutes(), "/projects");
    const status = await screen.findByRole("combobox", { name: "状态" });

    for (const [label, projectId, excludedId, urlValue] of [
      ["待标注", "44", "43", "pending"],
      ["进行中", "43", "44", "in_progress"],
      ["已完成", "41", "44", "completed"],
    ]) {
      fireEvent.mouseDown(status);
      await userEvent.click(await screen.findByText(label, { selector: ".mzs-ant-select-item-option-content" }));
      expect(new URLSearchParams(history.location.search).get("status")).toBe(urlValue);
      expect(await screen.findByTestId(`mzs-project-enter-${projectId}`)).toBeTruthy();
      await waitFor(() => expect(screen.queryByTestId(`mzs-project-enter-${excludedId}`)).toBeNull());
    }

    fireEvent.mouseDown(status);
    await userEvent.click(await screen.findByText("全部状态", { selector: ".mzs-ant-select-item-option-content" }));
    expect(new URLSearchParams(history.location.search).has("status")).toBe(false);
    expect((await screen.findAllByText("4/8")).length).toBeGreaterThan(0);
    expect(screen.getByText("5/5")).toBeTruthy();
  });

  it("shows an empty result and a retryable error when the list request fails", async () => {
    const { queryClient } = await renderPage(await productionProjectRoutes(), "/projects");
    const { setMockScenario } = await import("../../api");

    setMockScenario("empty");
    await queryClient.invalidateQueries({ queryKey: ["mzs", "projects"] });
    expect(await screen.findByText("还没有项目")).toBeTruthy();

    setMockScenario("error");
    await queryClient.invalidateQueries({ queryKey: ["mzs", "projects"] });
    expect(await screen.findByText("加载失败")).toBeTruthy();
    expect(screen.getByRole("button", { name: "重试" })).toBeTruthy();
  });

  it("shows an accessible loading state while project-list permissions are resolving", async () => {
    const APIHooks = await import("../../api/hooks");
    spyOn(APIHooks, "usePermissions").mockReturnValue({ has: () => false, isLoading: true } as never);
    const { ProjectsListPage } = await import("./ProjectsListPage");
    await renderPage(<ProjectsListPage />, "/projects");

    expect(screen.getByRole("status")).toBeTruthy();
    expect(screen.getByText("加载中", { selector: ".sr-only" })).toBeTruthy();
  });

  it("resolves a settings draft before allowing Back from the settings modal", async () => {
    const { history } = await renderPage(await productionProjectRoutes(), "/projects?q=导入");
    await userEvent.click(await screen.findByTestId("mzs-project-settings-44", {}, { timeout: 2500 }));
    const title = await screen.findByTestId("mzs-settings-title");
    await userEvent.type(title, " draft");
    history.goBack();
    await userEvent.click(await screen.findByTestId("mzs-unsaved-keep"));
    expect(title).toHaveValue("导入功能自动化测试 draft");
    expect(history.location.pathname).toBe("/projects");
    expect(new URLSearchParams(history.location.search).get("settingsProjectId")).toBe("44");
    history.goBack();
    await userEvent.click(await screen.findByTestId("mzs-unsaved-discard"));
    await waitFor(() => expect(history.location.pathname).toBe("/projects"));
  });

  it("opens settings from the Data Manager header", async () => {
    const { DataManagerPage } = await import("../../../pages/DataManager/DataManager");
    const openSettings = mock(() => undefined);
    const path = "/projects/44/data?task=25&tab=2#task";
    const { history } = await renderPage(
      <ProjectContext.Provider value={{ project: { id: 44 } } as React.ContextType<typeof ProjectContext>}>
        <DataManagerPage.context openSettings={openSettings} />
      </ProjectContext.Provider>,
      path,
    );
    await userEvent.click(await screen.findByRole("button", { name: "设置" }));
    expect(openSettings).toHaveBeenCalledTimes(1);
    expect(history.location.pathname).toBe("/projects/44/data");
    expect(history.length).toBe(2);
  });

  it("opens the project settings route and returns to the previous data page with its query", async () => {
    const { ProjectSettingsPage } = await import("./ProjectSettingsPage");
    const { Route } = await import("react-router-dom");
    const { history } = await renderPage(
      <Route path="/projects/:id/settings" component={ProjectSettingsPage} />,
      "/projects/44/settings",
      "mock",
      undefined,
      "/projects/44/data?tab=2",
    );
    expect(await screen.findByTestId("mzs-project-settings-page")).toContainElement(
      await screen.findByTestId("mzs-settings-general"),
    );
    await userEvent.click(screen.getByTestId("mzs-settings-close"));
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
    await userEvent.click(screen.getByTestId("mzs-settings-close"));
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

    history.goBack();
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

  it.each([
    "storage?open=source",
    "webhooks",
    "ml",
    "labeling",
  ])("routes legacy %s to modal settings", async (section) => {
    const { history } = await renderPage(await productionProjectRoutes(), `/projects/44/settings/${section}`);
    expect(await screen.findByTestId("mzs-settings-general")).toBeTruthy();
    expect(history.location.pathname).toBe("/projects/44/settings");
    expect(screen.queryByTestId("mzs-settings-native-storage")).toBeNull();
    expect(screen.queryByTestId("mzs-settings-native-webhooks")).toBeNull();
  });

  it("walks the danger zone from clear confirmation to a maintenance job", async () => {
    await renderPage(await productionProjectRoutes(), "/projects/44/settings");

    await userEvent.click(await screen.findByTestId("mzs-settings-tab-danger"));
    expect(screen.queryByRole("button", { name: "预览影响" })).toBeNull();
    await userEvent.click(await screen.findByTestId("mzs-danger-clear-tasks"));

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
    await userEvent.click(await screen.findByTestId("mzs-project-delete-44"));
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
    expect(await screen.findByText("项目名称不一致，请刷新后重新输入")).toBeTruthy();
    expect(screen.getByTestId("mzs-project-delete-dialog")).toBeTruthy();
    expect(calls).toEqual([
      ["deleteProject", { params: { pk: 44 }, body: { project_name: "导入功能自动化测试" }, suppressError: true }],
    ]);

    outcome = { $meta: { ok: true } };
    await userEvent.click(confirm);
    await waitFor(() => expect(screen.queryByTestId("mzs-project-delete-dialog")).not.toBeVisible(), { timeout: 2500 });
    expect(calls).toHaveLength(2);
    expect(await screen.findByText("已删除项目 导入功能自动化测试")).toBeTruthy();
  });

  it("blocks enabling without a compatible binding and explains why", async () => {
    const { ProjectSettingsModal } = await import("./ProjectSettingsModal");
    await renderPage(<ProjectSettingsModal projectId={44} onClose={() => undefined} />, "/projects");
    fireEvent.click(await screen.findByTestId("mzs-settings-tab-prelabel"));
    expect(await screen.findByText("请先在模型仓库为此项目绑定兼容模型，再启用智能预标注。")).toBeTruthy();
    const enable = screen.getByRole("switch", { name: "开启智能预标注" });
    expect(enable).toBeDisabled();
    expect(enable).toHaveAttribute("aria-checked", "false");
  });

  it("lets project settings unbind its current model and keeps the confirmation explicit", async () => {
    const { ProjectSettingsModal } = await import("./ProjectSettingsModal");
    const { mzsKeys } = await import("../../api/hooks");
    const original = globalThis.fetch;
    const writes: Array<{ path: string; version: string | null; body: unknown }> = [];
    globalThis.fetch = (async (input, init) => {
      const path = new URL(String(input), window.location.href).pathname;
      if (path.endsWith("/model-binding") && init?.method === "PUT") {
        writes.push({ path, version: new Headers(init.headers).get("If-Match"), body: JSON.parse(String(init.body)) });
        return Response.json(null);
      }
      if (path.endsWith("/model-binding"))
        return Response.json({ model_id: 11, endpoint_revision: 17, config_digest: "current" });
      if (path.endsWith("/prelabel-policy"))
        return Response.json({
          enabled: false,
          trigger: "manual",
          display_threshold: 0.35,
          accept_threshold: 0.9,
          auto_accept: false,
          version: 7,
        });
      if (path.endsWith("/compatibility"))
        return Response.json({
          compatible: true,
          endpoint_revision: 17,
          config_revision: "current",
          capabilities: { modes: ["batch"] },
        });
      if (path.endsWith("/models")) return Response.json({ results: [{ id: 11, name: "Bound model" }] });
      return Response.json({
        project: { id: 44, title: "Project", version: 92 },
        model_binding: { model_id: 11, endpoint_revision: 17, config_digest: "current" },
        prelabel_policy: {
          enabled: false,
          trigger: "manual",
          display_threshold: 0.35,
          accept_threshold: 0.9,
          auto_accept: false,
          version: 7,
        },
      });
    }) as typeof fetch;
    try {
      await renderPage(<ProjectSettingsModal projectId={44} onClose={() => undefined} />, "/", "real", (client) => {
        client.setQueryData(mzsKeys.access, {
          permissions: ["projects.view", "projects.change", "prelabel.manage", "models.view", "models.bind"],
        });
      });
      fireEvent.click(await screen.findByTestId("mzs-settings-tab-prelabel"));
      expect(await screen.findByTestId("mzs-settings-bound-model")).toBeTruthy();
      expect(screen.getByTestId("mzs-settings-bound-model").textContent).toContain("Bound model");
      fireEvent.click(screen.getByTestId("mzs-settings-unbind-model"));
      const confirmation = await screen.findByText(/确认解除项目/);
      const dialog = confirmation.closest<HTMLElement>('[role="dialog"]')!;
      fireEvent.click(within(dialog).getByRole("button", { name: "解除绑定" }));
      await waitFor(() =>
        expect(writes).toEqual([
          {
            path: expect.stringMatching(/\/projects\/44\/model-binding$/),
            version: '"92"',
            body: { model_id: null },
          },
        ]),
      );
    } finally {
      globalThis.fetch = original;
    }
  });

  it("keeps the policy draft on conflict and retries using the reloaded version", async () => {
    const { ProjectSettingsModal } = await import("./ProjectSettingsModal");
    const { mzsKeys } = await import("../../api/hooks");
    const original = fetch;
    const policy = {
      enabled: true,
      trigger: "manual",
      display_threshold: 0.35,
      accept_threshold: 0.9,
      auto_accept: false,
      version: 7,
    };
    let version = 7;
    const writes: Array<{ path: string; version: string | null; body: unknown }> = [];
    globalThis.fetch = (async (input, init) => {
      const path = String(input);
      if (init?.method === "PUT") {
        writes.push({ path, version: new Headers(init.headers).get("If-Match"), body: JSON.parse(String(init.body)) });
        if (version === 7) {
          version = 8;
          return Response.json({ error: { code: "VERSION_CONFLICT", message: "stale" } }, { status: 409 });
        }
        return Response.json({ ...policy, enabled: false, version: 9 });
      }
      if (path.endsWith("/prelabel-policy")) return Response.json({ ...policy, version });
      if (path.endsWith("/compatibility"))
        return Response.json({
          compatible: true,
          endpoint_revision: 17,
          config_revision: "current",
          capabilities: { modes: ["batch"] },
        });
      if (path.includes("/models")) return Response.json({ results: [{ id: 11, name: "Bound model" }] });
      return Response.json({
        project: { id: 44, title: "Project", version: 92 },
        model_binding: { model_id: 11, endpoint_revision: 17, config_digest: "current" },
        prelabel_policy: policy,
      });
    }) as typeof fetch;
    try {
      await renderPage(<ProjectSettingsModal projectId={44} onClose={() => undefined} />, "/", "real", (client) => {
        client.setQueryData(mzsKeys.access, {
          permissions: ["projects.view", "projects.change", "prelabel.manage", "models.view", "models.bind"],
        });
      });
      fireEvent.click(await screen.findByTestId("mzs-settings-tab-prelabel"));
      const enable = await screen.findByRole("switch", { name: "开启智能预标注" });
      await waitFor(() => expect(enable).toBeEnabled());
      expect(enable).toHaveAttribute("aria-checked", "true");
      expect(screen.getByRole("combobox")).toBeDisabled();
      expect(screen.getAllByRole("switch")[1]).toBeDisabled();
      fireEvent.click(enable);
      fireEvent.click(screen.getByTestId("mzs-settings-prelabel-save"));
      await waitFor(() =>
        expect(writes).toEqual([
          {
            path: expect.stringMatching(/\/projects\/44\/prelabel-policy$/),
            version: '"7"',
            body: {
              enabled: false,
              trigger: "manual",
              display_threshold: 0.35,
              accept_threshold: 0.9,
              auto_accept: false,
            },
          },
        ]),
      );
      const reload = await screen.findByRole("button", { name: "放弃当前修改并加载最新策略" });
      expect(enable).toBeDisabled();
      expect(enable).toHaveAttribute("aria-checked", "false");
      fireEvent.click(reload);
      await waitFor(() => expect(enable).toBeEnabled());
      expect(enable).toHaveAttribute("aria-checked", "true");
      fireEvent.click(enable);
      fireEvent.click(screen.getByTestId("mzs-settings-prelabel-save"));
      await waitFor(() => expect(writes.map((write) => write.version)).toEqual(['"7"', '"8"']));
      expect(writes[1].body).toEqual(writes[0].body);
    } finally {
      globalThis.fetch = original;
    }
  });

  it("checks the final label config and uses the returned endpoint revision when creating", async () => {
    const { CreateProjectPage } = await import("./CreateProjectPage");
    const { mzsKeys } = await import("../../api/hooks");
    const original = fetch;
    const requests: Array<[string, unknown]> = [];
    window.sessionStorage.setItem(
      "mzs.create-project.draft",
      JSON.stringify({ title: "Project", prelabelEnabled: true, modelId: 11, autoAccept: true }),
    );
    globalThis.fetch = (async (input, init) => {
      const path = String(input).split("?")[0];
      if (init?.method === "POST") requests.push([path, JSON.parse(String(init.body))]);
      if (path.endsWith("/compatibility"))
        return Response.json({
          compatible: true,
          capabilities: { modes: ["batch"] },
          endpoint_revision: 19,
          issues: [],
          proposed_label_map: { yes: "yes" },
        });
      if (path.endsWith("/models")) return Response.json({ results: [{ id: 11, name: "Compatible model" }] });
      return Response.json({ project: { id: 55, title: "Project" } }, { status: 201 });
    }) as typeof fetch;
    try {
      const { history } = await renderPage(<CreateProjectPage />, "/projects/create", "real", (client) => {
        client.setQueryData(mzsKeys.access, {
          permissions: ["projects.create", "prelabel.manage", "models.view", "models.bind"],
        });
      });
      await waitFor(() => expect(screen.getByRole("switch", { name: "开启智能预标注" })).toBeEnabled());
      fireEvent.click(screen.getByRole("radio", { name: "红色" }));
      fireEvent.click(screen.getByTestId("mzs-create-next"));
      await screen.findByTestId("mzs-create-config");
      const config = '<View><Text name="text" value="$text" /></View>';
      fireEvent.change(screen.getByTestId("mzs-create-config"), { target: { value: config } });
      const submit = screen.getByTestId("mzs-create-submit");
      fireEvent.click(submit);
      fireEvent.click(submit);
      await waitFor(() => expect(history.location.pathname).toBe("/projects/55/data"));
      expect(requests).toEqual([
        [expect.stringMatching(/\/models\/11\/compatibility$/), { label_config: config }],
        [
          expect.stringMatching(/\/projects$/),
          {
            title: "Project",
            description: "",
            color: "#FF4C25",
            label_config: config,
            prelabel: {
              enabled: true,
              model_id: 11,
              label_map: { yes: "yes" },
              expected_endpoint_revision: 19,
              trigger: "manual",
              display_threshold: 0.35,
              accept_threshold: 0.9,
              auto_accept: false,
            },
          },
        ],
      ]);
    } finally {
      globalThis.fetch = original;
    }
  });

  it("saves the selected project colour and shows it in the list", async () => {
    await renderPage(await productionProjectRoutes(), "/projects");
    await screen.findByTestId("mzs-projects-table");

    const openDots = await screen.findAllByTestId("mzs-project-color-dot", {}, { timeout: 2500 });
    expect(openDots.length).toBeGreaterThan(0);

    await userEvent.click(await screen.findByTestId("mzs-project-settings-44"));
    expect(await screen.findByTestId("mzs-settings-general")).toBeTruthy();
    await userEvent.click(screen.getByRole("radio", { name: "绿色" }));
    await userEvent.click(screen.getByTestId("mzs-settings-general-save"));
    await waitFor(() => expect(screen.getByTestId("mzs-settings-general")).toBeTruthy());
    await userEvent.click(screen.getByTestId("mzs-settings-close"));

    await waitFor(() => {
      const dots = screen.getAllByTestId("mzs-project-color-dot");
      expect(dots.some((dot) => dot.getAttribute("data-color") === "#9AC422")).toBe(true);
    });
  });

  it("clears the project colour from settings and saves null", async () => {
    await renderPage(await productionProjectRoutes(), "/projects");
    await screen.findByTestId("mzs-projects-table");

    await userEvent.click(await screen.findByTestId("mzs-project-settings-44"));
    expect(await screen.findByTestId("mzs-settings-general")).toBeTruthy();
    const clear = screen.getByTestId("mzs-settings-color-clear");
    expect(clear).not.toBeDisabled();

    await userEvent.click(clear);
    expect(clear).toBeDisabled();
    await userEvent.click(screen.getByTestId("mzs-settings-general-save"));
    await waitFor(() => expect(screen.getByTestId("mzs-settings-general")).toBeTruthy());
    await userEvent.click(screen.getByTestId("mzs-settings-close"));

    await waitFor(() => {
      const row = screen.getByText("导入功能自动化测试").closest("tr");
      expect(row).not.toBeNull();
      expect(row?.querySelector('[data-testid="mzs-project-color-dot"]')?.getAttribute("data-color")).toBe("#D9D9D9");
    });
  });

  it("keeps the project filters inside the table card", async () => {
    await renderPage(await productionProjectRoutes(), "/projects");
    await screen.findByTestId("mzs-projects-table");
    const filters = await screen.findByRole("group", { name: "项目" });
    const card = filters.closest('[class*="ant-card"]');
    expect(card).not.toBeNull();
    expect(card).toContainElement(screen.getByTestId("mzs-projects-table"));
  });

  it("keeps the two-step form input and guards unsaved navigation", async () => {
    const { CreateProjectPage } = await import("./CreateProjectPage");
    await renderPage(<CreateProjectPage />, "/projects/create");

    // 第 1 步：未填名称不能进入下一步，错误可见且输入不丢。
    await userEvent.click(screen.getByTestId("mzs-create-next"));
    expect(await screen.findByText("请填写项目名称")).toBeTruthy();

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
