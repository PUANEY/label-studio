/**
 * 真实模式下项目颜色设置的原生 PATCH 契约：未改色不发送 color，清除才发 null，重开回显清除结果。
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Router } from "react-router-dom";
import { createMemoryHistory } from "history";
import { MzsAntProvider } from "../../ui/theme";
import type { ProjectDetail } from "../../types";

globalThis.location ??= window.location;
globalThis.ShadowRoot ??= window.ShadowRoot;
globalThis.HTMLBodyElement ??= window.HTMLBodyElement;
globalThis.HTMLHtmlElement ??= window.HTMLHtmlElement;

const AuthProviderModule = await import("@humansignal/core/providers/AuthProvider");
const I18nModule = await import("../../i18n");
const ApiProviderModule = await import("../../../providers/ApiProvider");
const { mzsKeys } = await import("../../api/hooks");
const { scopeMzsKey } = await import("../../api/keys");
const { setMode, resetMock } = await import("../../api");
const { mockServer } = await import("../../api/mock/store");
const { ProjectSettingsModal } = await import("./ProjectSettingsModal");

const authState = {
  user: { id: 3, email: "admin@mzs.local", first_name: "王", last_name: "十九" },
  isLoading: false,
  refetch: () => undefined,
  update: async () => undefined,
  permissions: { can: () => true, canAny: () => true, canAll: () => true },
};

type ProjectState = {
  id?: number;
  color: string | null;
  version: number;
  failMzsDetailGet?: number;
  failNativeGet?: number;
  hangMzsDetailGet?: boolean;
  hangNativeGet?: boolean;
  updateConflict?: number;
};
type NativeCall = {
  target: string;
  options?: {
    params?: { pk: number };
    body?: Record<string, unknown>;
    suppressError?: boolean;
  };
};

type ProjectStateMap = Record<string, ProjectState>;

const normalizeProjectStates = (input: ProjectState | ProjectStateMap): ProjectStateMap => {
  if ("color" in input) {
    const state = input as ProjectState;
    return { [String(state.id ?? 44)]: state };
  }
  return input as ProjectStateMap;
};

const installFetch = (input: ProjectState | ProjectStateMap) => {
  const states = normalizeProjectStates(input);
  const original = globalThis.fetch;
  const requests: string[] = [];
  globalThis.fetch = (async (input) => {
    const path = String(input);
    requests.push(path);
    const projectId = path.match(/\/api\/mzs\/v1\/projects\/(\d+)/)?.[1];
    const state = projectId ? states[projectId] : undefined;
    if (state) {
      if (state.hangMzsDetailGet) return new Promise<Response>(() => {});
      if ((state.failMzsDetailGet ?? 0) > 0) {
        state.failMzsDetailGet = (state.failMzsDetailGet ?? 0) - 1;
        return Response.json(
          { error: { code: "SERVICE_UNAVAILABLE", message: "detail unavailable" } },
          { status: 503, headers: { "Content-Type": "application/json" } },
        );
      }
      return Response.json({
        project: {
          id: Number(projectId),
          title: "导入功能自动化测试",
          description: "",
          color: state.color,
          creator: { id: 3, display_name: "王十九", email: "admin@mzs.local" },
          created_at: "2026-12-14T16:40:00+08:00",
          total: 16,
          finished: 0,
          status: "pending",
          version: state.version,
        },
        model_binding: null,
        prelabel_policy: {
          enabled: false,
          trigger: "manual",
          display_threshold: 0.35,
          auto_accept: false,
          accept_threshold: 0.9,
          version: 1,
        },
      });
    }
    return Response.json(
      { error: { code: "NOT_FOUND", message: "not found" } },
      { status: 404, headers: { "Content-Type": "application/json" } },
    );
  }) as typeof fetch;
  return { original, requests };
};

const installApi = (
  input: ProjectState | ProjectStateMap,
  options?: { deferUpdate?: boolean; deferExecution?: boolean; onConflict?: () => void },
) => {
  const states = normalizeProjectStates(input);
  const calls: NativeCall[] = [];
  let resolveUpdate: (() => void) | undefined;
  let resolveNative: (() => void) | undefined;
  let deferNative = false;
  const callApi = mock(async (target: string, targetOptions?: NativeCall["options"]) => {
    calls.push({ target, options: targetOptions });
    const projectId = targetOptions?.params?.pk ?? 44;
    const state = states[String(projectId)] ?? states["44"];
    if (!state) throw new Error(`missing state for project ${projectId}`);
    if (target === "project") {
      if (state.hangNativeGet) return new Promise<never>(() => {});
      if ((state.failNativeGet ?? 0) > 0) {
        state.failNativeGet = (state.failNativeGet ?? 0) - 1;
        return {
          $meta: { ok: false, status: 503 },
          status: 503,
          response: { code: "SERVICE_UNAVAILABLE", detail: "native detail unavailable" },
        };
      }
      const response = {
        $meta: { ok: true },
        label_config: "<View></View>",
        sampling: "Sequential sampling",
        show_instruction: false,
        expert_instruction: "",
        show_collab_predictions: false,
        color: state.color,
      };
      if (deferNative) {
        deferNative = false;
        await new Promise<void>((resolve) => {
          resolveNative = resolve;
        });
      }
      return response;
    }
    if (target === "updateProject") {
      if ((state.updateConflict ?? 0) > 0) {
        state.updateConflict = (state.updateConflict ?? 0) - 1;
        options?.onConflict?.();
        return {
          $meta: { ok: false, status: 409 },
          status: 409,
          response: { code: "VERSION_CONFLICT", detail: "stale version" },
        };
      }
      if (options?.deferExecution) {
        await new Promise<void>((resolve) => {
          resolveUpdate = resolve;
        });
      }
      const body = targetOptions?.body ?? {};
      if ("color" in body) state.color = (body.color as string | null) ?? null;
      // Real native ProjectSerializer has no version field: MZS detail version stays authoritative.
      const responseColor = state.color;
      if (options?.deferUpdate) {
        await new Promise<void>((resolve) => {
          resolveUpdate = resolve;
        });
      }
      return { $meta: { ok: true }, id: projectId, color: responseColor };
    }
    throw new Error(`unexpected callApi target: ${target}`);
  });
  spyOn(ApiProviderModule, "useAPI").mockReturnValue({ callApi } as never);
  return Object.assign(calls, {
    resolveUpdate: () => {
      resolveUpdate?.();
    },
    resolveNative: () => {
      resolveNative?.();
    },
    setDeferNative: (value: boolean) => {
      deferNative = value;
    },
  });
};

const projectSettingsNativeKey = (projectId: number) =>
  scopeMzsKey([...mzsKeys.project(projectId), "settings"], { organization_id: 1, user_id: 3 });

const renderModal = async (
  projectId: number,
  options?: { onClose?: () => void; queryClient?: QueryClient; mode?: "real" | "mock" },
) => {
  if (options?.mode === "mock") setMode("mock");
  else setMode("real");
  I18nModule.setLocale("zh-CN");
  const queryClient = options?.queryClient ?? new QueryClient({ defaultOptions: { queries: { retry: false } } });
  queryClient.setQueryData(mzsKeys.access, {
    organization_id: 1,
    user_id: 3,
    permissions: ["projects.view", "projects.change"],
    menu_tree: [],
    access_version: 1,
  });
  const history = createMemoryHistory({ initialEntries: ["/"] });
  const view = render(
    <QueryClientProvider client={queryClient}>
      <Router history={history}>
        <MzsAntProvider>
          <ProjectSettingsModal projectId={projectId} onClose={options?.onClose ?? (() => undefined)} />
        </MzsAntProvider>
      </Router>
    </QueryClientProvider>,
  );
  return { ...view, queryClient };
};

const renderMockModal = async (projectId: number, options?: { onClose?: () => void; queryClient?: QueryClient }) => {
  return renderModal(projectId, { ...options, mode: "mock" });
};

const renderModals = async (projectIds: number[], options?: { queryClient?: QueryClient; mode?: "real" | "mock" }) => {
  if (options?.mode === "mock") setMode("mock");
  else setMode("real");
  I18nModule.setLocale("zh-CN");
  const queryClient = options?.queryClient ?? new QueryClient({ defaultOptions: { queries: { retry: false } } });
  queryClient.setQueryData(mzsKeys.access, {
    organization_id: 1,
    user_id: 3,
    permissions: ["projects.view", "projects.change"],
    menu_tree: [],
    access_version: 1,
  });
  const history = createMemoryHistory({ initialEntries: ["/"] });
  const view = render(
    <QueryClientProvider client={queryClient}>
      <Router history={history}>
        <MzsAntProvider>
          {projectIds.map((projectId) => (
            <ProjectSettingsModal key={projectId} projectId={projectId} onClose={() => undefined} />
          ))}
        </MzsAntProvider>
      </Router>
    </QueryClientProvider>,
  );
  return { ...view, queryClient };
};

const waitForSaveReady = async () => {
  await waitFor(() => expect(screen.getByRole("radio", { name: "绿色" })).not.toBeDisabled());
  await waitFor(() =>
    expect(screen.getByTestId("mzs-settings-general-save").className).not.toContain("mzs-ant-btn-loading"),
  );
};

const expectClearedState = () => {
  expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBeNull();
  expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-checked")).toBeNull();
  expect(screen.getByTestId("mzs-settings-color-clear")).toBeDisabled();
  const colorRadios = Array.from(
    screen.getByTestId("mzs-project-color-picker").querySelectorAll('input[type="radio"]'),
  );
  expect(colorRadios.every((radio) => !(radio as HTMLInputElement).checked)).toBe(true);
};

describe("mzs project settings color real PATCH", () => {
  beforeEach(() => {
    spyOn(AuthProviderModule, "useAuth").mockReturnValue(authState as never);
  });

  afterEach(() => {
    window.localStorage.removeItem("mzs.api.mode");
    window.sessionStorage.clear();
  });

  const expectSavedPrompt = async () => {
    expect(await screen.findByText("已保存设置")).toBeTruthy();
    expect(screen.queryByText("请继续编辑")).toBeNull();
  };

  const expectClearSurvivesRefreshFailure = async (failures: { mzs?: boolean; native?: boolean }) => {
    const state: ProjectState = { color: "#FF750F80", version: 7 };
    const fetchControl = installFetch(state);
    const calls = installApi(state);
    try {
      const first = await renderModal(44);
      await screen.findByTestId("mzs-settings-general");
      expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBe("#FF750F80");

      if (failures.mzs) state.failMzsDetailGet = 1;
      if (failures.native) state.failNativeGet = 1;

      await userEvent.click(screen.getByTestId("mzs-settings-color-clear"));
      await userEvent.click(screen.getByTestId("mzs-settings-general-save"));

      await waitFor(() => expect(calls.filter((call) => call.target === "updateProject")).toHaveLength(1));
      const update = calls.find((call) => call.target === "updateProject");
      expect(update?.options?.params).toEqual({ pk: 44 });
      expect(update?.options?.body).toHaveProperty("color", null);
      expect(update?.options?.body).toMatchObject({ title: "导入功能自动化测试" });

      await waitForSaveReady();
      if (failures.mzs) await waitFor(() => expect(state.failMzsDetailGet).toBe(0));
      if (failures.native) await waitFor(() => expect(state.failNativeGet).toBe(0));
      await expectSavedPrompt();
      expectClearedState();

      await userEvent.click(screen.getByTestId("mzs-settings-close"));
      first.unmount();

      await renderModal(44);
      await screen.findByTestId("mzs-settings-general");
      await waitForSaveReady();
      expectClearedState();
    } finally {
      globalThis.fetch = fetchControl.original;
    }
  };

  it("omits an unchanged legacy eight-digit colour when renaming and re-reads it", async () => {
    const state: ProjectState = { color: "#FF750F80", version: 7 };
    const fetchControl = installFetch(state);
    const calls = installApi(state);
    try {
      await renderModal(44);
      await screen.findByTestId("mzs-settings-general");
      expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBe("#FF750F80");

      await userEvent.type(screen.getByTestId("mzs-settings-title"), " 重命名");
      await userEvent.click(screen.getByTestId("mzs-settings-general-save"));

      await waitFor(() => expect(calls.filter((call) => call.target === "updateProject")).toHaveLength(1));
      const update = calls.find((call) => call.target === "updateProject");
      expect(update?.options?.params).toEqual({ pk: 44 });
      expect(update?.options?.body).not.toHaveProperty("color");
      expect(update?.options?.body).toMatchObject({
        title: "导入功能自动化测试 重命名",
        sampling: "Sequential sampling",
      });

      await waitFor(() =>
        expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBe("#FF750F80"),
      );
      expect(
        fetchControl.requests.filter((path) => path.includes("/api/mzs/v1/projects/44")).length,
      ).toBeGreaterThanOrEqual(2);
    } finally {
      globalThis.fetch = fetchControl.original;
    }
  });

  it("follows a same-version detail refresh after an external colour change and omits color on rename", async () => {
    const state: ProjectState = { color: "#FF750F80", version: 7 };
    const fetchControl = installFetch(state);
    const calls = installApi(state);
    try {
      const view = await renderModal(44);
      await screen.findByTestId("mzs-settings-general");
      expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBe("#FF750F80");

      // A native PATCH elsewhere changes the colour without bumping the MZS detail version.
      state.color = "#9AC422";
      await act(async () => {
        await view.queryClient.invalidateQueries({ queryKey: mzsKeys.project(44) });
      });

      await waitFor(() => expect(screen.getByRole("radio", { name: "绿色" })).toBeChecked());
      expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-checked")).toBeNull();

      await userEvent.type(screen.getByTestId("mzs-settings-title"), " 重命名");
      await userEvent.click(screen.getByTestId("mzs-settings-general-save"));

      await waitFor(() => expect(calls.filter((call) => call.target === "updateProject")).toHaveLength(1));
      const update = calls.find((call) => call.target === "updateProject");
      expect(update?.options?.params).toEqual({ pk: 44 });
      expect(update?.options?.body).not.toHaveProperty("color");
      expect(update?.options?.body).toMatchObject({
        title: "导入功能自动化测试 重命名",
        sampling: "Sequential sampling",
      });
    } finally {
      globalThis.fetch = fetchControl.original;
    }
  });

  it("sends color:null when clearing and shows the cleared state after reopening", async () => {
    const state: ProjectState = { color: "#FF750F80", version: 7 };
    const fetchControl = installFetch(state);
    const calls = installApi(state);
    try {
      const first = await renderModal(44);
      await screen.findByTestId("mzs-settings-general");
      expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBe("#FF750F80");

      await userEvent.click(screen.getByTestId("mzs-settings-color-clear"));
      await userEvent.click(screen.getByTestId("mzs-settings-general-save"));

      await waitFor(() => expect(calls.filter((call) => call.target === "updateProject")).toHaveLength(1));
      const update = calls.find((call) => call.target === "updateProject");
      expect(update?.options?.params).toEqual({ pk: 44 });
      expect(update?.options?.body).toHaveProperty("color", null);

      await waitForSaveReady();
      await expectSavedPrompt();
      expectClearedState();
      await userEvent.click(screen.getByTestId("mzs-settings-close"));
      first.unmount();

      await renderModal(44);
      await screen.findByTestId("mzs-settings-general");
      await waitForSaveReady();
      expectClearedState();
    } finally {
      globalThis.fetch = fetchControl.original;
    }
  });

  it("sends the newly selected preset colour as a six-digit value", async () => {
    const state: ProjectState = { color: "#FF750F80", version: 7 };
    const fetchControl = installFetch(state);
    const calls = installApi(state);
    try {
      await renderModal(44);
      await screen.findByTestId("mzs-settings-general");

      await userEvent.click(screen.getByRole("radio", { name: "绿色" }));
      await userEvent.click(screen.getByTestId("mzs-settings-general-save"));

      await waitFor(() => expect(calls.filter((call) => call.target === "updateProject")).toHaveLength(1));
      const update = calls.find((call) => call.target === "updateProject");
      expect(update?.options?.body).toHaveProperty("color", "#9AC422");
    } finally {
      globalThis.fetch = fetchControl.original;
    }
  });

  it("disables the colour picker during a pending PATCH and keeps the saved selection", async () => {
    const state: ProjectState = { color: "#FF750F80", version: 7 };
    const fetchControl = installFetch(state);
    const calls = installApi(state, { deferUpdate: true });
    try {
      await renderModal(44);
      await screen.findByTestId("mzs-settings-general");

      await userEvent.click(screen.getByRole("radio", { name: "绿色" }));
      await userEvent.click(screen.getByTestId("mzs-settings-general-save"));

      await waitFor(() => expect(calls.filter((call) => call.target === "updateProject")).toHaveLength(1));
      await waitFor(() => expect(screen.getByRole("radio", { name: "蓝色" })).toBeDisabled());
      expect(screen.getByTestId("mzs-settings-color-clear")).toBeDisabled();
      expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-disabled")).toBe("true");
      const customInput = screen.getByTestId("mzs-project-color-picker").querySelector('input[type="color"]');
      expect(customInput).toHaveProperty("disabled", true);
      expect(screen.getByTestId("mzs-project-color-custom-apply")).toBeDisabled();

      const blue = screen.getByRole("radio", { name: "蓝色" });
      await userEvent.click(blue);
      expect(blue).not.toBeChecked();
      expect(screen.getByRole("radio", { name: "绿色" })).toBeChecked();

      await act(async () => {
        calls.resolveUpdate();
        await Promise.resolve();
      });

      await waitFor(() => expect(screen.getByTestId("mzs-settings-color-clear")).not.toBeDisabled());
      const update = calls.find((call) => call.target === "updateProject");
      expect(update?.options?.body).toHaveProperty("color", "#9AC422");
      expect(screen.getByRole("radio", { name: "绿色" })).toBeChecked();
      expect(screen.getByRole("radio", { name: "蓝色" })).not.toBeChecked();
    } finally {
      globalThis.fetch = fetchControl.original;
    }
  });

  it("keeps the cleared colour when the native detail refetch returns 503", async () => {
    await expectClearSurvivesRefreshFailure({ native: true });
  });

  it("keeps the cleared colour when the MZS detail refetch returns 503", async () => {
    await expectClearSurvivesRefreshFailure({ mzs: true });
  });

  it("keeps the cleared PATCH cache when both detail refetches return 503", async () => {
    await expectClearSurvivesRefreshFailure({ mzs: true, native: true });
  });

  it("uses a fresh native colour when the MZS detail refresh fails", async () => {
    const state: ProjectState = { color: "#FF750F80", version: 7 };
    const fetchControl = installFetch(state);
    installApi(state);
    try {
      const view = await renderModal(44);
      await screen.findByTestId("mzs-settings-general");
      expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBe("#FF750F80");

      state.color = "#9AC422";
      state.failMzsDetailGet = 1;
      await act(async () => {
        await Promise.all([
          view.queryClient.invalidateQueries({ queryKey: mzsKeys.project(44) }).catch(() => undefined),
          view.queryClient.invalidateQueries({ queryKey: projectSettingsNativeKey(44) }).catch(() => undefined),
        ]);
      });

      await waitFor(() => expect(screen.getByRole("radio", { name: "绿色" })).toBeChecked());
      expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBeNull();
    } finally {
      globalThis.fetch = fetchControl.original;
    }
  });

  it("does not fall back to an older native cache when the detail refresh fails", async () => {
    const state: ProjectState = { color: "#FF750F80", version: 7 };
    const fetchControl = installFetch(state);
    installApi(state);
    try {
      const view = await renderModal(44);
      await screen.findByTestId("mzs-settings-general");

      state.color = "#9AC422";
      await act(async () => {
        await view.queryClient.invalidateQueries({ queryKey: mzsKeys.project(44) });
      });
      await waitFor(() => expect(screen.getByRole("radio", { name: "绿色" })).toBeChecked());

      // Simulate an older native colour cache receiving a newer cache timestamp.
      const nativeData = view.queryClient.getQueryData<Record<string, unknown>>(projectSettingsNativeKey(44));
      view.queryClient.setQueryData(projectSettingsNativeKey(44), { ...nativeData, color: "#FF750F80" });

      state.failMzsDetailGet = 1;
      state.failNativeGet = 1;
      await act(async () => {
        await Promise.all([
          view.queryClient.invalidateQueries({ queryKey: mzsKeys.project(44) }).catch(() => undefined),
          view.queryClient.invalidateQueries({ queryKey: projectSettingsNativeKey(44) }).catch(() => undefined),
        ]);
      });

      await waitFor(() => expect(screen.getByRole("radio", { name: "绿色" })).toBeChecked());
      expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBeNull();
    } finally {
      globalThis.fetch = fetchControl.original;
    }
  });

  it("does not let a stale rename PATCH response overwrite a newer refreshed colour", async () => {
    const state: ProjectState = { color: "#FF750F80", version: 7 };
    const fetchControl = installFetch(state);
    const calls = installApi(state, { deferUpdate: true });
    try {
      const view = await renderModal(44);
      await screen.findByTestId("mzs-settings-general");

      await userEvent.type(screen.getByTestId("mzs-settings-title"), " 重命名");
      await userEvent.click(screen.getByTestId("mzs-settings-general-save"));
      await waitFor(() => expect(calls.filter((call) => call.target === "updateProject")).toHaveLength(1));

      // Another window changes colour and this page refreshes to it while the rename PATCH is pending.
      state.color = "#9AC422";
      await act(async () => {
        await Promise.all([
          view.queryClient.invalidateQueries({ queryKey: mzsKeys.project(44) }),
          view.queryClient.invalidateQueries({ queryKey: projectSettingsNativeKey(44) }),
        ]);
      });
      await waitFor(() => expect(screen.getByRole("radio", { name: "绿色" })).toBeChecked());

      // The delayed rename response carries the old colour; the following refresh fails.
      state.failMzsDetailGet = 1;
      state.failNativeGet = 1;
      await act(async () => {
        calls.resolveUpdate();
        await Promise.resolve();
      });

      await waitForSaveReady();
      await waitFor(() => expect(state.failMzsDetailGet).toBe(0));
      await waitFor(() => expect(state.failNativeGet).toBe(0));
      await expectSavedPrompt();
      expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBeNull();
      expect(screen.getByRole("radio", { name: "绿色" })).toBeChecked();
      expect(screen.getByRole("radio", { name: "橙色" })).not.toBeChecked();
      const cached = view.queryClient.getQueryData<{ project: { color: string | null } }>(mzsKeys.project(44));
      expect(cached?.project.color).toBe("#9AC422");
    } finally {
      globalThis.fetch = fetchControl.original;
    }
  });

  it("finishes saving and keeps colour controls usable when detail refreshes hang", async () => {
    const state: ProjectState = { color: "#FF750F80", version: 7 };
    const fetchControl = installFetch(state);
    const calls = installApi(state);
    try {
      await renderModal(44);
      await screen.findByTestId("mzs-settings-general");

      state.hangMzsDetailGet = true;
      state.hangNativeGet = true;
      await userEvent.click(screen.getByRole("radio", { name: "绿色" }));
      await userEvent.click(screen.getByTestId("mzs-settings-general-save"));

      await waitFor(() => expect(calls.filter((call) => call.target === "updateProject")).toHaveLength(1));
      await waitForSaveReady();
      await expectSavedPrompt();
      expect(screen.getByRole("radio", { name: "绿色" })).toBeChecked();
      expect(screen.getByTestId("mzs-settings-color-clear")).not.toBeDisabled();
      expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBeNull();
    } finally {
      state.hangMzsDetailGet = false;
      state.hangNativeGet = false;
      globalThis.fetch = fetchControl.original;
    }
  });

  it("continues save-and-continue while detail refreshes hang", async () => {
    const state: ProjectState = { color: "#FF750F80", version: 7 };
    const fetchControl = installFetch(state);
    const calls = installApi(state);
    const onClose = mock();
    try {
      await renderModal(44, { onClose });
      await screen.findByTestId("mzs-settings-general");

      state.hangMzsDetailGet = true;
      state.hangNativeGet = true;
      await userEvent.type(screen.getByTestId("mzs-settings-title"), " 重命名");
      await userEvent.click(screen.getByTestId("mzs-settings-close"));
      await userEvent.click(await screen.findByTestId("mzs-unsaved-save"));

      await waitFor(() => expect(calls.filter((call) => call.target === "updateProject")).toHaveLength(1));
      await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
      const update = calls.find((call) => call.target === "updateProject");
      expect(update?.options?.body).toMatchObject({ title: "导入功能自动化测试 重命名" });
    } finally {
      state.hangMzsDetailGet = false;
      state.hangNativeGet = false;
      globalThis.fetch = fetchControl.original;
    }
  });
});

describe("mzs project settings color request generations", () => {
  it("ignores a slow native response from an earlier round after a later MZS refresh returns 503", async () => {
    const state: ProjectState = { color: "#FF750F80", version: 7 };
    const fetchControl = installFetch(state);
    const calls = installApi(state);
    try {
      const view = await renderModal(44);
      await screen.findByTestId("mzs-settings-general");
      await waitForSaveReady();

      // Start a slow native request A while the server still has the legacy colour.
      calls.setDeferNative(true);
      let pendingNativeRefresh: Promise<unknown> | undefined;
      await act(async () => {
        pendingNativeRefresh = view.queryClient
          .invalidateQueries({ queryKey: projectSettingsNativeKey(44) })
          .catch(() => undefined);
        await Promise.resolve();
      });
      await waitFor(() => expect(calls.filter((call) => call.target === "project").length).toBeGreaterThanOrEqual(2));
      await act(async () => {
        await Promise.resolve();
      });

      // The next MZS detail read sees a newer colour and succeeds.
      state.color = "#9AC422";
      await act(async () => {
        await view.queryClient.invalidateQueries({ queryKey: mzsKeys.project(44) });
      });
      await waitFor(() => expect(screen.getByRole("radio", { name: "绿色" })).toBeChecked());

      // A later MZS detail refresh fails; then the old native response arrives.
      state.failMzsDetailGet = 1;
      await act(async () => {
        await view.queryClient.invalidateQueries({ queryKey: mzsKeys.project(44) }).catch(() => undefined);
      });
      await waitFor(() => expect(state.failMzsDetailGet).toBe(0));
      await act(async () => {
        calls.resolveNative();
        await pendingNativeRefresh;
      });
      await act(async () => {
        await Promise.resolve();
      });

      expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBeNull();
      expect(screen.getByRole("radio", { name: "绿色" })).toBeChecked();
      expect(screen.getByRole("radio", { name: "橙色" })).not.toBeChecked();
    } finally {
      globalThis.fetch = fetchControl.original;
    }
  });

  const expectClearSurvivesReopenWithContinuedFailure = async (failure: "native" | "mzs" | "both") => {
    const state: ProjectState = { color: "#FF750F80", version: 7 };
    const fetchControl = installFetch(state);
    const calls = installApi(state);
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    try {
      const first = await renderModal(44, { queryClient });
      await screen.findByTestId("mzs-settings-general");
      await waitForSaveReady();

      if (failure === "native" || failure === "both") state.failNativeGet = 1;
      if (failure === "mzs" || failure === "both") state.failMzsDetailGet = 1;
      await userEvent.click(screen.getByTestId("mzs-settings-color-clear"));
      await userEvent.click(screen.getByTestId("mzs-settings-general-save"));
      await waitFor(() => expect(calls.filter((call) => call.target === "updateProject")).toHaveLength(1));
      await waitForSaveReady();
      await expectClearedState();
      first.unmount();

      // Reopen with the same QueryClient while the failed GET continues to return 503.
      if (failure === "native" || failure === "both") state.failNativeGet = 1;
      if (failure === "mzs" || failure === "both") state.failMzsDetailGet = 1;
      const second = await renderModal(44, { queryClient });
      await screen.findByTestId("mzs-settings-general");
      if (failure === "native" || failure === "both") {
        await waitFor(() => expect(state.failNativeGet).toBe(0));
      }
      if (failure === "mzs" || failure === "both") {
        await waitFor(() => expect(state.failMzsDetailGet).toBe(0));
      }
      await act(async () => {
        await Promise.resolve();
        await Promise.resolve();
      });
      await waitForSaveReady();
      await expectClearedState();
      const cached = queryClient.getQueryData<ProjectDetail>(mzsKeys.project(44));
      expect(cached?.project.color).toBeNull();
      expect(cached?.project.version).toBe(7);
      second.unmount();
    } finally {
      globalThis.fetch = fetchControl.original;
    }
  };

  it("keeps the cleared colour across reopen on the same QueryClient when native GET keeps returning 503", async () => {
    await expectClearSurvivesReopenWithContinuedFailure("native");
  });

  it("keeps the cleared colour across reopen on the same QueryClient when MZS detail GET keeps returning 503", async () => {
    await expectClearSurvivesReopenWithContinuedFailure("mzs");
  });

  it("keeps the cleared colour across reopen on the same QueryClient when both GETs keep returning 503", async () => {
    await expectClearSurvivesReopenWithContinuedFailure("both");
  });
});

describe("mzs project settings color mock saves", () => {
  it("commits the PATCH result before background refresh so consecutive saves use the new version", async () => {
    resetMock();
    installApi({ color: null, version: 3 });
    const originalHandle = mockServer.handle.bind(mockServer);
    const patchVersions: Array<string | number | undefined> = [];
    let hangDetail = false;
    let releaseHang: (() => void) | undefined;
    const handleSpy = spyOn(mockServer, "handle").mockImplementation((async (
      method: string,
      path: string,
      options?: { ifMatch?: number | string },
    ) => {
      if (method === "PATCH" && path === "/projects/44") patchVersions.push(options?.ifMatch);
      if (hangDetail && method === "GET" && path === "/projects/44") {
        await new Promise<void>((resolve) => {
          releaseHang = resolve;
        });
      }
      return originalHandle(method, path, options);
    }) as typeof mockServer.handle);
    let view: Awaited<ReturnType<typeof renderMockModal>> | undefined;
    try {
      view = await renderMockModal(44);
      await screen.findByTestId("mzs-settings-general");
      await waitForSaveReady();

      hangDetail = true;
      await userEvent.click(screen.getByRole("radio", { name: "绿色" }));
      await userEvent.click(screen.getByTestId("mzs-settings-general-save"));
      await waitFor(() => expect(patchVersions).toHaveLength(1));
      await waitForSaveReady();
      expect(screen.getByRole("radio", { name: "绿色" })).toBeChecked();
      expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBeNull();

      // The detail GET is still hung; a second save must use version 4, not 3.
      await userEvent.click(screen.getByRole("radio", { name: "蓝色" }));
      await userEvent.click(screen.getByTestId("mzs-settings-general-save"));
      await waitFor(() => expect(patchVersions).toHaveLength(2));
      await waitForSaveReady();
      expect(patchVersions).toEqual([3, 4]);
      expect(screen.getByRole("radio", { name: "蓝色" })).toBeChecked();
      expect(screen.getByRole("radio", { name: "绿色" })).not.toBeChecked();
      expect(view?.queryByText("版本冲突，请刷新后重试")).toBeNull();
      const cached = view?.queryClient.getQueryData<ProjectDetail>(mzsKeys.project(44));
      expect(cached?.project.version).toBe(5);
    } finally {
      hangDetail = false;
      releaseHang?.();
      handleSpy.mockRestore();
      view?.unmount();
    }
  });
});

describe("mzs project settings color R7 concurrency", () => {
  it("does not leak a native success from project 44 into another project's fallback", async () => {
    const state44: ProjectState = { id: 44, color: "#FF750F80", version: 7 };
    const state45: ProjectState = { id: 45, color: "#9AC422", version: 4 };
    const fetchControl = installFetch({ "44": state44, "45": state45 });
    const calls = installApi({ "44": state44, "45": state45 });
    try {
      const view = await renderModals([44, 45]);
      await waitFor(() => expect(view.getAllByTestId("mzs-settings-general")).toHaveLength(2));
      const panels = view.getAllByTestId("mzs-settings-general");
      const panel44 = within(panels[0] as HTMLElement);
      const panel45 = within(panels[1] as HTMLElement);
      await waitFor(() => {
        expect(panel44.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBe("#FF750F80");
        expect(panel45.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBeNull();
        expect(panel45.getByRole("radio", { name: "绿色" })).toBeChecked();
      });

      // Project 45's MZS detail refresh fails; its native 45 cache stays green.
      state45.failMzsDetailGet = 1;
      await act(async () => {
        await view.queryClient.invalidateQueries({ queryKey: mzsKeys.project(45) }).catch(() => undefined);
      });
      await waitFor(() => expect(state45.failMzsDetailGet).toBe(0));
      await waitFor(() => expect(panel45.getByRole("radio", { name: "绿色" })).toBeChecked());

      // A slow native read for project 44 starts after 45's failed detail round,
      // then returns 44's old colour. It must not become 45's fallback.
      calls.setDeferNative(true);
      let pendingNative: Promise<unknown> | undefined;
      await act(async () => {
        pendingNative = view.queryClient
          .invalidateQueries({ queryKey: projectSettingsNativeKey(44) })
          .catch(() => undefined);
        await Promise.resolve();
      });
      await waitFor(() =>
        expect(
          calls.filter((call) => call.target === "project" && call.options?.params?.pk === 44).length,
        ).toBeGreaterThanOrEqual(2),
      );
      await act(async () => {
        await Promise.resolve();
      });
      await act(async () => {
        calls.resolveNative();
        await pendingNative;
        await Promise.resolve();
      });

      await waitFor(() => expect(panel45.getByRole("radio", { name: "绿色" })).toBeChecked());
      expect(panel45.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBeNull();
      expect(panel44.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBe("#FF750F80");
      const cached45 = view.queryClient.getQueryData<ProjectDetail>(mzsKeys.project(45));
      expect(cached45?.project.color).toBe("#9AC422");
      view.unmount();
    } finally {
      globalThis.fetch = fetchControl.original;
    }
  });

  it("keeps an adopted native fallback colour across a second round where both GETs fail", async () => {
    const state: ProjectState = { color: "#FF750F80", version: 7 };
    const fetchControl = installFetch(state);
    installApi(state);
    try {
      const view = await renderModal(44);
      await screen.findByTestId("mzs-settings-general");
      await waitForSaveReady();

      // Round 1: MZS detail fails, native succeeds with a newer colour.
      state.color = "#9AC422";
      state.failMzsDetailGet = 1;
      await act(async () => {
        await Promise.all([
          view.queryClient.invalidateQueries({ queryKey: mzsKeys.project(44) }).catch(() => undefined),
          view.queryClient.invalidateQueries({ queryKey: projectSettingsNativeKey(44) }).catch(() => undefined),
        ]);
      });
      await waitFor(() => expect(screen.getByRole("radio", { name: "绿色" })).toBeChecked());
      await waitFor(() => expect(state.failMzsDetailGet).toBe(0));

      // Round 2: both GETs fail; the trusted fallback colour must not revert.
      state.failMzsDetailGet = 1;
      state.failNativeGet = 1;
      await act(async () => {
        await Promise.all([
          view.queryClient.invalidateQueries({ queryKey: mzsKeys.project(44) }).catch(() => undefined),
          view.queryClient.invalidateQueries({ queryKey: projectSettingsNativeKey(44) }).catch(() => undefined),
        ]);
      });
      await waitFor(() => expect(state.failMzsDetailGet).toBe(0));
      await waitFor(() => expect(state.failNativeGet).toBe(0));
      await waitForSaveReady();
      expect(screen.getByRole("radio", { name: "绿色" })).toBeChecked();
      expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBeNull();
      const cached = view.queryClient.getQueryData<ProjectDetail>(mzsKeys.project(44));
      expect(cached?.project.color).toBe("#9AC422");
      expect(cached?.project.version).toBe(7);
    } finally {
      globalThis.fetch = fetchControl.original;
    }
  });

  it("accepts a same-round native fallback when detail success and failure share the same millisecond", async () => {
    const state: ProjectState = { color: "#FF750F80", version: 7 };
    const fetchControl = installFetch(state);
    installApi(state);
    const dateSpy = spyOn(Date, "now").mockReturnValue(1700000000000);
    try {
      const view = await renderModal(44);
      await screen.findByTestId("mzs-settings-general");
      await waitForSaveReady();

      state.color = "#9AC422";
      state.failMzsDetailGet = 1;
      await act(async () => {
        await Promise.all([
          view.queryClient.invalidateQueries({ queryKey: mzsKeys.project(44) }).catch(() => undefined),
          view.queryClient.invalidateQueries({ queryKey: projectSettingsNativeKey(44) }).catch(() => undefined),
        ]);
      });

      await waitFor(() => expect(screen.getByRole("radio", { name: "绿色" })).toBeChecked());
      await waitFor(() => expect(state.failMzsDetailGet).toBe(0));
      const cached = view.queryClient.getQueryData<ProjectDetail>(mzsKeys.project(44));
      expect(cached?.project.color).toBe("#9AC422");
      expect(cached?.project.version).toBe(7);
    } finally {
      dateSpy.mockRestore();
      globalThis.fetch = fetchControl.original;
    }
  });

  it("does not let a late colour PATCH overwrite a newer colour read while it was in flight", async () => {
    const state: ProjectState = { color: "#FF750F80", version: 7 };
    const fetchControl = installFetch(state);
    const calls = installApi(state, { deferUpdate: true });
    try {
      const view = await renderModal(44);
      await screen.findByTestId("mzs-settings-general");
      await waitForSaveReady();

      await userEvent.click(screen.getByRole("radio", { name: "绿色" }));
      await userEvent.click(screen.getByTestId("mzs-settings-general-save"));
      await waitFor(() => expect(calls.filter((call) => call.target === "updateProject")).toHaveLength(1));

      // Another window changes colour to blue and this page reads it while PATCH is pending.
      state.color = "#617ADA";
      await act(async () => {
        await Promise.all([
          view.queryClient.invalidateQueries({ queryKey: mzsKeys.project(44) }),
          view.queryClient.invalidateQueries({ queryKey: projectSettingsNativeKey(44) }),
        ]);
      });
      // The in-flight user choice remains visible until the PATCH settles.
      await waitFor(() => expect(screen.getByRole("radio", { name: "绿色" })).toBeChecked());

      await act(async () => {
        calls.resolveUpdate();
        await Promise.resolve();
      });
      await waitForSaveReady();
      await waitFor(() => expect(screen.getByRole("radio", { name: "蓝色" })).toBeChecked());
      expect(screen.getByRole("radio", { name: "绿色" })).not.toBeChecked();
      const cached = view.queryClient.getQueryData<ProjectDetail>(mzsKeys.project(44));
      expect(cached?.project.color).toBe("#617ADA");
      expect(cached?.project.version).toBe(7);
    } finally {
      globalThis.fetch = fetchControl.original;
    }
  });

  it("keeps the last read state and refetches when a colour PATCH conflicts", async () => {
    const state: ProjectState = { color: "#FF750F80", version: 7, updateConflict: 1 };
    const fetchControl = installFetch(state);
    const calls = installApi(state);
    try {
      const view = await renderModal(44);
      await screen.findByTestId("mzs-settings-general");
      await waitForSaveReady();
      const requestsBeforeConflict = fetchControl.requests.length;

      await userEvent.click(screen.getByRole("radio", { name: "绿色" }));
      await userEvent.click(screen.getByTestId("mzs-settings-general-save"));

      await waitFor(() => expect(calls.filter((call) => call.target === "updateProject")).toHaveLength(1));
      await waitFor(() => expect(state.updateConflict).toBe(0));
      await view.findByText("数据已被他人修改，请刷新后重试");

      const cached = view.queryClient.getQueryData<ProjectDetail>(mzsKeys.project(44));
      expect(cached?.project.color).toBe("#FF750F80");
      expect(cached?.project.version).toBe(7);
      expect(state.color).toBe("#FF750F80");
      await waitFor(() =>
        expect(
          fetchControl.requests.slice(requestsBeforeConflict).filter((path) => path.includes("/api/mzs/v1/projects/44"))
            .length,
        ).toBeGreaterThanOrEqual(1),
      );
    } finally {
      globalThis.fetch = fetchControl.original;
    }
  });

  it("independent R7: canceled native request cannot replace a newer native fallback in the same round", async () => {
    const state: ProjectState = { color: "#FF750F80", version: 7 };
    const fetchControl = installFetch(state);
    const calls = installApi(state);
    try {
      const view = await renderModal(44);
      await waitForSaveReady();
      const nativeKey = projectSettingsNativeKey(44);
      const filters = { queryKey: nativeKey, exact: true };
      state.failMzsDetailGet = 1;
      await act(async () => {
        await view.queryClient.invalidateQueries({ queryKey: mzsKeys.project(44) });
      });
      state.color = "#9AC422";
      calls.setDeferNative(true);
      let first: Promise<void>;
      await act(async () => {
        first = view.queryClient.invalidateQueries(filters);
        await Promise.resolve();
      });
      await waitFor(() => expect(calls.filter((c) => c.target === "project")).toHaveLength(2));
      state.color = "#617ADA";
      await act(async () => {
        await view.queryClient.invalidateQueries(filters);
      });
      await waitFor(() => expect(screen.getByRole("radio", { name: "蓝色" })).toBeChecked());
      await act(async () => {
        calls.resolveNative();
        await first;
        await Promise.resolve();
      });
      const detail = view.queryClient.getQueryData<ProjectDetail>(mzsKeys.project(44));
      expect(detail?.project.color).toBe("#617ADA");
      expect(screen.getByRole("radio", { name: "蓝色" })).toBeChecked();
    } finally {
      globalThis.fetch = fetchControl.original;
    }
  });

  it("independent R7: a read before server executes a successful PATCH must not be presented as the saved colour", async () => {
    const state: ProjectState = { color: "#FF750F80", version: 7 };
    const fetchControl = installFetch(state);
    const calls = installApi(state, { deferExecution: true });
    try {
      const view = await renderModal(44);
      await waitForSaveReady();
      await userEvent.click(screen.getByRole("radio", { name: "绿色" }));
      await userEvent.click(screen.getByTestId("mzs-settings-general-save"));
      await waitFor(() => expect(calls.filter((c) => c.target === "updateProject")).toHaveLength(1));
      state.color = "#617ADA";
      await act(async () => {
        await Promise.all([
          view.queryClient.invalidateQueries({ queryKey: mzsKeys.project(44) }),
          view.queryClient.invalidateQueries({ queryKey: projectSettingsNativeKey(44) }),
        ]);
      });
      state.failMzsDetailGet = 1;
      state.failNativeGet = 1;
      await act(async () => {
        calls.resolveUpdate();
        await Promise.resolve();
      });
      await waitForSaveReady();
      const detail = view.queryClient.getQueryData<ProjectDetail>(mzsKeys.project(44));
      expect(state.color).toBe("#9AC422");
      expect(detail?.project.color).toBe("#9AC422");
      expect(screen.getByTestId("mzs-settings-color-unconfirmed")).toBeTruthy();
    } finally {
      globalThis.fetch = fetchControl.original;
    }
  });

  it("scopes project detail cache by account/organization and never borrows another scope's detail", async () => {
    const state: ProjectState = { color: "#FF750F80", version: 7 };
    const fetchControl = installFetch(state);
    installApi(state);
    try {
      const view = await renderModal(44);
      await screen.findByTestId("mzs-settings-general");
      await waitForSaveReady();
      expect(view.queryClient.getQueryData<ProjectDetail>(mzsKeys.project(44))?.project.color).toBe("#FF750F80");

      state.failMzsDetailGet = 1;
      await act(async () => {
        view.queryClient.setQueryData(mzsKeys.access, {
          organization_id: 2,
          user_id: 9,
          permissions: ["projects.view", "projects.change"],
          menu_tree: [],
          access_version: 2,
        });
      });

      await waitFor(() => expect(state.failMzsDetailGet).toBe(0));
      await waitFor(() => expect(screen.queryByTestId("mzs-settings-general")).toBeNull());
      expect(screen.queryByRole("radio", { name: "橙色" })).toBeNull();
      expect(view.queryClient.getQueryData<ProjectDetail>(mzsKeys.project(44))?.project.color).toBe("#FF750F80");
    } finally {
      globalThis.fetch = fetchControl.original;
    }
  });

  it("keeps the general draft and color intent when a 409 refetch returns a new version", async () => {
    const state: ProjectState = { color: "#FF750F80", version: 7, updateConflict: 1 };
    const fetchControl = installFetch(state);
    const calls = installApi(state, {
      onConflict: () => {
        state.version = 8;
        state.color = "#617ADA";
      },
    });
    try {
      const view = await renderModal(44);
      await screen.findByTestId("mzs-settings-general");
      await waitForSaveReady();

      await userEvent.type(screen.getByTestId("mzs-settings-title"), " 草稿");
      await userEvent.click(screen.getByRole("radio", { name: "绿色" }));
      await userEvent.click(screen.getByTestId("mzs-settings-general-save"));

      await waitFor(() => expect(calls.filter((call) => call.target === "updateProject")).toHaveLength(1));
      await view.findByText("数据已被他人修改，请刷新后重试");
      await waitFor(() => expect(state.version).toBe(8));

      expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBeNull();
      expect(screen.getByRole("radio", { name: "绿色" })).toBeChecked();
      expect(screen.getByTestId("mzs-settings-title")).toHaveValue("导入功能自动化测试 草稿");

      // The draft survives the conflict refresh; closing still asks about unsaved changes.
      await userEvent.click(screen.getByTestId("mzs-settings-close"));
      expect(await screen.findByTestId("mzs-settings-unsaved")).toBeTruthy();
      await userEvent.click(screen.getByTestId("mzs-unsaved-keep"));

      // Retrying uses the refreshed server baseline and commits the preserved draft.
      await userEvent.click(screen.getByTestId("mzs-settings-general-save"));
      await waitFor(() => expect(calls.filter((call) => call.target === "updateProject")).toHaveLength(2));
      await waitForSaveReady();
      expect(await screen.findByText("已保存设置")).toBeTruthy();
      expect(state.color).toBe("#9AC422");
      expect(screen.getByRole("radio", { name: "绿色" })).toBeChecked();
      expect(view.queryClient.getQueryData<ProjectDetail>(mzsKeys.project(44))?.project.version).toBe(8);
    } finally {
      globalThis.fetch = fetchControl.original;
    }
  });
});
