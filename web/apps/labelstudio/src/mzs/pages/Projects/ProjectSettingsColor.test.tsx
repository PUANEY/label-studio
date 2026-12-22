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
const { setMode } = await import("../../api");
const { ProjectSettingsModal } = await import("./ProjectSettingsModal");

const authState = {
  user: { id: 3, email: "admin@mzs.local", first_name: "王", last_name: "十九" },
  isLoading: false,
  refetch: () => undefined,
  update: async () => undefined,
  permissions: { can: () => true, canAny: () => true, canAll: () => true },
};

type ProjectState = { color: string | null; version: number };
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

const installApi = (state: ProjectState) => {
  const calls: NativeCall[] = [];
  const callApi = mock(async (target: string, options?: NativeCall["options"]) => {
    calls.push({ target, options });
    if (target === "project") {
      return {
        $meta: { ok: true },
        label_config: "<View></View>",
        sampling: "Sequential sampling",
        show_instruction: false,
        expert_instruction: "",
        show_collab_predictions: false,
      };
    }
    if (target === "updateProject") {
      const body = options?.body ?? {};
      if ("color" in body) state.color = (body.color as string | null) ?? null;
      state.version += 1;
      return { $meta: { ok: true }, id: 44, color: state.color, version: state.version };
    }
    throw new Error(`unexpected callApi target: ${target}`);
  });
  spyOn(ApiProviderModule, "useAPI").mockReturnValue({ callApi } as never);
  return calls;
};

const renderModal = async (projectId: number) => {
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
          <ProjectSettingsModal projectId={projectId} onClose={() => undefined} />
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

      await waitFor(() => expect(screen.getByTestId("mzs-settings-color-clear")).toBeDisabled());
      await userEvent.click(screen.getByTestId("mzs-settings-close"));
      first.unmount();

      await renderModal(44);
      await screen.findByTestId("mzs-settings-general");
      expect(screen.getByTestId("mzs-settings-color-clear")).toBeDisabled();
      expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-color")).toBeNull();
      expect(screen.getByTestId("mzs-project-color-custom").getAttribute("data-checked")).toBeNull();
      const colorRadios = Array.from(
        screen.getByTestId("mzs-project-color-picker").querySelectorAll('input[type="radio"]'),
      );
      expect(colorRadios.every((radio) => !(radio as HTMLInputElement).checked)).toBe(true);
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
});
