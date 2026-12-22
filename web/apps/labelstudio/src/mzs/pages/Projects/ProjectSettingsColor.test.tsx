/**
 * 真实模式下项目颜色设置的原生 PATCH 契约：未改色不发送 color，清除才发 null，重开回显清除结果。
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Router } from "react-router-dom";
import { createMemoryHistory } from "history";
import { MzsAntProvider } from "../../ui/theme";

globalThis.location ??= window.location;
globalThis.ShadowRoot ??= window.ShadowRoot;
globalThis.HTMLBodyElement ??= window.HTMLBodyElement;
globalThis.HTMLHtmlElement ??= window.HTMLHtmlElement;

const AuthProviderModule = await import("@humansignal/core/providers/AuthProvider");
const I18nModule = await import("../../i18n");
const ApiProviderModule = await import("../../../providers/ApiProvider");
const { mzsKeys } = await import("../../api/hooks");
const { scopeMzsKey } = await import("../../api/keys");
const { setMode } = await import("../../api");
const { ProjectSettingsModal } = await import("./ProjectSettingsModal");

const authState = {
  user: { id: 3, email: "admin@mzs.local", first_name: "王", last_name: "十九" },
  isLoading: false,
  refetch: () => undefined,
  update: async () => undefined,
  permissions: { can: () => true, canAny: () => true, canAll: () => true },
};

type ProjectState = {
  color: string | null;
  version: number;
  failMzsDetailGet?: number;
  failNativeGet?: number;
  hangMzsDetailGet?: boolean;
  hangNativeGet?: boolean;
  sameVersionOnPatch?: boolean;
};
type NativeCall = {
  target: string;
  options?: {
    params?: { pk: number };
    body?: Record<string, unknown>;
    suppressError?: boolean;
  };
};

const installFetch = (state: ProjectState) => {
  const original = globalThis.fetch;
  const requests: string[] = [];
  globalThis.fetch = (async (input) => {
    const path = String(input);
    requests.push(path);
    if (path.includes("/api/mzs/v1/projects/44")) {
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
          id: 44,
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

const installApi = (state: ProjectState, options?: { deferUpdate?: boolean }) => {
  const calls: NativeCall[] = [];
  let resolveUpdate: (() => void) | undefined;
  const callApi = mock(async (target: string, targetOptions?: NativeCall["options"]) => {
    calls.push({ target, options: targetOptions });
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
      return {
        $meta: { ok: true },
        label_config: "<View></View>",
        sampling: "Sequential sampling",
        show_instruction: false,
        expert_instruction: "",
        show_collab_predictions: false,
        color: state.color,
      };
    }
    if (target === "updateProject") {
      const body = targetOptions?.body ?? {};
      if ("color" in body) state.color = (body.color as string | null) ?? null;
      if (!state.sameVersionOnPatch) state.version += 1;
      const responseColor = state.color;
      const responseVersion = state.version;
      if (options?.deferUpdate) {
        await new Promise<void>((resolve) => {
          resolveUpdate = resolve;
        });
      }
      return { $meta: { ok: true }, id: 44, color: responseColor, version: responseVersion };
    }
    throw new Error(`unexpected callApi target: ${target}`);
  });
  spyOn(ApiProviderModule, "useAPI").mockReturnValue({ callApi } as never);
  return Object.assign(calls, {
    resolveUpdate: () => {
      resolveUpdate?.();
    },
  });
};

const projectSettingsNativeKey = (projectId: number) =>
  scopeMzsKey([...mzsKeys.project(projectId), "settings"], { organization_id: 1, user_id: 3 });

const renderModal = async (projectId: number, options?: { onClose?: () => void }) => {
  setMode("real");
  I18nModule.setLocale("zh-CN");
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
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

describe("mzs project settings color real PATCH", () => {
  beforeEach(() => {
    spyOn(AuthProviderModule, "useAuth").mockReturnValue(authState as never);
  });

  afterEach(() => {
    window.localStorage.removeItem("mzs.api.mode");
    window.sessionStorage.clear();
  });

  const waitForSaveReady = async () => {
    await waitFor(() => expect(screen.getByRole("radio", { name: "绿色" })).not.toBeDisabled());
    await waitFor(() =>
      expect(screen.getByTestId("mzs-settings-general-save").className).not.toContain("mzs-ant-btn-loading"),
    );
  };

  const expectSavedPrompt = async () => {
    expect(await screen.findByText("已保存设置")).toBeTruthy();
    expect(screen.queryByText("请继续编辑")).toBeNull();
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

  const expectClearSurvivesRefreshFailure = async (failures: { mzs?: boolean; native?: boolean }) => {
    const state: ProjectState = { color: "#FF750F80", version: 7, sameVersionOnPatch: true };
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
    const state: ProjectState = { color: "#FF750F80", version: 7, sameVersionOnPatch: true };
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
