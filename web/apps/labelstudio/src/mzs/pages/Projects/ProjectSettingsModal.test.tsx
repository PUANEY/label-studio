import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Router } from "react-router-dom";
import { createMemoryHistory } from "history";
import { MzsAntProvider } from "../../ui/theme";

globalThis.location ??= window.location;
globalThis.ShadowRoot ??= window.ShadowRoot;
globalThis.HTMLBodyElement ??= window.HTMLBodyElement;
globalThis.HTMLHtmlElement ??= window.HTMLHtmlElement;

const AuthProviderModule = await import("@humansignal/core/providers/AuthProvider");
const ApiProviderModule = await import("../../../providers/ApiProvider");
const I18nModule = await import("../../i18n");
const ApiModule = await import("../../api");
const { mzsKeys } = await import("../../api/hooks");
const { ProjectSettingsModal } = await import("./ProjectSettingsModal");
const { ProjectsListPage } = await import("./ProjectsListPage");
const { ProjectContext } = await import("../../../providers/ProjectProvider");
const { DataManagerPage, DmFocusBar } = await import("../../../pages/DataManager/DataManager");

const authState = {
  user: { id: 3, email: "admin@mzs.local", first_name: "王", last_name: "十九" },
  isLoading: false,
  refetch: () => undefined,
  update: async () => undefined,
  permissions: { can: () => true, canAny: () => true, canAll: () => true },
};

const renderNode = (
  node: React.ReactNode,
  path: string,
  permissions = ["projects.view", "projects.change", "projects.purge"],
) => {
  ApiModule.setMode("mock");
  ApiModule.resetMock();
  I18nModule.setLocale("zh-CN");
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  queryClient.setQueryData(mzsKeys.access, {
    organization_id: 1,
    user_id: 3,
    permissions,
    menu_tree: [],
    access_version: 1,
  });
  const history = createMemoryHistory({ initialEntries: [path] });
  const view = render(
    <QueryClientProvider client={queryClient}>
      <Router history={history}>
        <MzsAntProvider>{node}</MzsAntProvider>
      </Router>
    </QueryClientProvider>,
  );
  return { history, ...view };
};

describe("project settings modal entry points", () => {
  beforeEach(() => {
    spyOn(AuthProviderModule, "useAuth").mockReturnValue(authState as never);
    spyOn(ApiProviderModule, "useAPI").mockReturnValue({
      callApi: mock(async () => ({ $meta: { ok: true } })),
    } as never);
  });

  afterEach(() => {
    I18nModule.setLocale("zh-CN");
    window.localStorage.removeItem("mzs.api.mode");
    window.sessionStorage.clear();
  });

  it("opens the shared modal from the project list", async () => {
    const { history } = renderNode(<ProjectsListPage />, "/projects?q=导入");
    await userEvent.click(await screen.findByTestId("mzs-project-settings-44"));
    expect(history.location.pathname).toBe("/projects");
    expect(await screen.findByRole("dialog")).toBeTruthy();
    expect(screen.getByTestId("mzs-project-settings")).toBeTruthy();
  });

  it("jumps via the focus guard and ignores navigation keys in text inputs", async () => {
    const move = mock();
    const focus = { rows: [{ id: 1 }, { id: 2 }, { id: 3 }], neighbor: () => ({ id: 2 }), move };
    const store = { SDK: { focus }, taskStore: { selected: { id: 1 } } };
    renderNode(
      <>
        <DmFocusBar store={store} />
        <input data-testid="edit-label" />
      </>,
      "/projects/44/data",
    );
    const key = { altKey: true, code: "BracketRight" };
    fireEvent.keyDown(screen.getByTestId("edit-label"), key);
    expect(move).not.toHaveBeenCalled();
    fireEvent.keyDown(document, key);
    expect(move).toHaveBeenCalledWith(1);
    fireEvent.click(screen.getByTestId("mzs-focus-list"));
    fireEvent.click(await screen.findByTestId("mzs-focus-task-3"));
    expect(move).toHaveBeenLastCalledWith(2);
  });

  it("uses the same settings callback from the data manager entry", async () => {
    const openSettings = mock(() => undefined);
    renderNode(
      <ProjectContext.Provider value={{ project: { id: 44 } } as React.ContextType<typeof ProjectContext>}>
        <DataManagerPage.context openSettings={openSettings} />
      </ProjectContext.Provider>,
      "/projects/44/data",
    );
    await userEvent.click(await screen.findByRole("button", { name: "设置" }));
    expect(openSettings).toHaveBeenCalledTimes(1);
  });

  it("starts cleanup only after the project name is entered and has no preview action", async () => {
    renderNode(<ProjectSettingsModal projectId={44} onClose={() => undefined} />, "/projects");
    await userEvent.click(await screen.findByTestId("mzs-settings-tab-danger"));
    expect(screen.queryByRole("button", { name: "预览影响" })).toBeNull();
    const clear = await screen.findByTestId("mzs-danger-clear-tasks");
    expect(clear).toHaveTextContent(/清\s*理/);
    await userEvent.click(clear);
    const dialog = await screen.findByTestId("mzs-danger-dialog");
    expect(dialog).toBeTruthy();
    const submit = await screen.findByTestId("mzs-danger-submit");
    expect(submit).toHaveTextContent(/清\s*理/);
    expect(submit).toBeDisabled();
    await userEvent.type(await screen.findByTestId("mzs-danger-name"), "错误名称");
    expect(submit).toBeDisabled();
    await userEvent.clear(screen.getByTestId("mzs-danger-name"));
    await userEvent.type(screen.getByTestId("mzs-danger-name"), "导入功能自动化测试");
    await waitFor(() => expect(submit).not.toBeDisabled());
  });
});
