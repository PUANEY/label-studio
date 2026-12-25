import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MzsAntProvider } from "../../ui/theme";

globalThis.location ??= window.location;
globalThis.ShadowRoot ??= window.ShadowRoot;
globalThis.HTMLBodyElement ??= window.HTMLBodyElement;
globalThis.HTMLHtmlElement ??= window.HTMLHtmlElement;

const auth = await import("@humansignal/core/providers/AuthProvider");
const api = await import("../../api");
const I18nModule = await import("../../i18n");
const initialLocale = I18nModule.getLocale();
const { ModelRegistryPage } = await import("./ModelRegistryPage");

it("uses the M0 table and keeps cached endpoints out of the bind-only view", async () => {
  spyOn(auth, "useAuth").mockReturnValue({ user: { id: 3 }, isLoading: false } as never);
  window.localStorage.setItem("mzs.api.mode", "mock");
  api.resetMock();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  try {
    render(
      <QueryClientProvider client={client}>
        <MzsAntProvider>
          <ModelRegistryPage />
        </MzsAntProvider>
      </QueryClientProvider>,
    );
    const table = await screen.findByTestId("mzs-models-table");
    expect(table.querySelector(".mzs-ant-table")).toBeTruthy();
    expect(screen.getByText("http://127.0.0.1:9091")).toBeTruthy();
    fireEvent.click(screen.getByTestId("mzs-model-edit-11"));
    expect(await screen.findByDisplayValue("http://127.0.0.1:9091")).toBeTruthy();

    api.setMockScenario("manager");
    // Keep the administrator's model response cached while only access changes.
    await client.invalidateQueries({ queryKey: ["mzs", "access"] });
    await waitFor(() => expect(screen.queryByTestId("mzs-model-create")).toBeNull());
    expect(screen.queryByText("http://127.0.0.1:9091")).toBeNull();
    expect(screen.queryByDisplayValue("http://127.0.0.1:9091")).toBeNull();
    expect(screen.queryByTestId("mzs-model-check-11")).toBeNull();
    expect(screen.queryByTestId("mzs-model-delete-11")).toBeNull();
    expect(screen.getByTestId("mzs-model-bind-11")).toBeTruthy();

    api.setMockScenario("annotator");
    await client.invalidateQueries({ queryKey: ["mzs", "access"] });
    expect(await screen.findByTestId("mzs-no-permission")).toBeTruthy();
    expect(screen.queryByTestId("mzs-models-table")).toBeNull();
  } finally {
    client.clear();
    api.resetMock();
    window.localStorage.removeItem("mzs.api.mode");
  }
});

it("shows the bound project name and opens the existing unbind confirmation", async () => {
  const originalFetch = globalThis.fetch;
  window.localStorage.setItem("mzs.api.mode", "real");
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const writes: unknown[] = [];
  let binding: { model_id: number } | null = { model_id: 11 };
  globalThis.fetch = (async (input, init) => {
    const path = new URL(String(input), window.location.href).pathname.replace("/api/mzs/v1", "");
    if (path === "/me/access")
      return Response.json({ permissions: ["models.view", "models.bind", "projects.view", "projects.change"] });
    if (path === "/models")
      return Response.json({
        count: 1,
        results: [
          {
            id: 11,
            name: "Detector",
            adapter: "native_v1",
            model_key: "detector",
            model_version: "1.0",
            runtime: null,
            capabilities: { modalities: ["image"], control_types: ["RectangleLabels"], modes: ["batch"] },
            health: "healthy",
            checked_at: null,
            latency_ms: 20,
            bound_project_count: binding ? 1 : 0,
            bound_projects: binding ? [{ id: 45, title: "Vehicle project" }] : [],
            enabled: true,
            version: 1,
          },
        ],
      });
    if (path === "/projects") return Response.json({ results: [{ id: 45, title: "Vehicle project", version: 7 }] });
    if (path === "/projects/45") return Response.json({ project: { id: 45, title: "Vehicle project", version: 42 } });
    if (path === "/projects/45/model-binding") {
      if (init?.method === "PUT") {
        writes.push({ version: new Headers(init.headers).get("If-Match"), body: JSON.parse(String(init.body)) });
        binding = null;
      }
      return Response.json(binding);
    }
    if (path === "/models/11/compatibility")
      return Response.json({
        compatible: true,
        endpoint_revision: 1,
        config_revision: "current",
        capabilities: { modalities: ["image"], control_types: ["RectangleLabels"], modes: ["batch"] },
        proposed_label_map: {},
      });
    throw new Error(`Unexpected request: ${path}`);
  }) as typeof fetch;

  try {
    render(
      <QueryClientProvider client={client}>
        <MzsAntProvider>
          <ModelRegistryPage />
        </MzsAntProvider>
      </QueryClientProvider>,
    );
    fireEvent.click(await screen.findByTestId("mzs-model-bound-projects-11"));
    expect(await screen.findByText("Vehicle project")).toBeTruthy();
    fireEvent.click(screen.getByTestId("mzs-model-bound-project-unbind-45"));
    const unbind = await screen.findByTestId<HTMLButtonElement>("mzs-model-unbind");
    await waitFor(() => expect(unbind.disabled).toBe(false));
    fireEvent.click(unbind);
    const confirmation = await screen.findByText(/Unbind model .*Vehicle project/);
    const dialog = confirmation.closest<HTMLElement>('[role="dialog"]')!;
    fireEvent.click(within(dialog).getByRole("button", { name: /^(解除绑定|Unbind)$/ }));
    await waitFor(() => expect(writes).toEqual([{ version: '"42"', body: { model_id: null } }]));
  } finally {
    globalThis.fetch = originalFetch;
    client.clear();
    window.localStorage.removeItem("mzs.api.mode");
  }
});

it("uses the project version and compatibility revision for binding and the new project version for unbinding", async () => {
  const originalFetch = globalThis.fetch;
  window.localStorage.setItem("mzs.api.mode", "real");
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const writes: Array<{ version: string | null; body: unknown }> = [];
  const capabilities = { control_types: ["RectangleLabels"] };
  let projectVersion = 42;
  let binding: { model_id: number } | null = null;
  let endpointRevision: number | undefined;
  let proposedLabelMap: Record<string, string> = { car: "车辆" };
  globalThis.fetch = (async (input, init) => {
    const path = new URL(String(input), window.location.href).pathname;
    switch (path.replace("/api/mzs/v1", "")) {
      case "/me/access":
        return Response.json({ permissions: ["models.view", "models.bind", "projects.view", "projects.change"] });
      case "/models":
        return Response.json({
          results: [
            {
              id: 11,
              name: "Detector",
              version: 3,
              health: "healthy",
              enabled: true,
              bound_project_count: binding ? 1 : 0,
              bound_projects: binding ? [{ id: 45, title: "Vehicle project" }] : [],
              capabilities,
            },
          ],
        });
      case "/projects":
        return Response.json({ results: [{ id: 45, title: "Vehicle project", version: 7 }] });
      case "/projects/45":
        return Response.json({ project: { id: 45, version: projectVersion } });
      case "/models/11/compatibility":
        return Response.json({
          compatible: true,
          capabilities,
          endpoint_revision: endpointRevision,
          proposed_label_map: proposedLabelMap,
        });
      case "/projects/45/model-binding":
        if (init?.method === "PUT") {
          const body = JSON.parse(String(init.body));
          writes.push({ version: new Headers(init.headers).get("If-Match"), body });
          binding = body.model_id === null ? null : { model_id: body.model_id };
          projectVersion += 1;
        }
        return Response.json(binding);
      default:
        throw new Error(`Unexpected request: ${path}`);
    }
  }) as typeof fetch;

  try {
    render(
      <QueryClientProvider client={client}>
        <MzsAntProvider>
          <ModelRegistryPage />
        </MzsAntProvider>
      </QueryClientProvider>,
    );
    const selectProject = async () => {
      fireEvent.click(await screen.findByTestId("mzs-model-bind-11"));
      const select = await screen.findByTestId("mzs-model-bind-project");
      fireEvent.mouseDown(within(select).getByRole("combobox"));
      fireEvent.click(await screen.findByText("Vehicle project"));
    };

    await selectProject();
    const confirm = screen.getByTestId<HTMLButtonElement>("mzs-model-bind-confirm");
    fireEvent.click(screen.getByTestId("mzs-model-compat-check"));
    expect(await screen.findByDisplayValue("car=车辆")).toBeTruthy();
    expect(confirm.disabled).toBe(true);
    fireEvent.click(confirm);
    expect(writes).toHaveLength(0);

    endpointRevision = 19;
    fireEvent.click(screen.getByTestId("mzs-model-compat-check"));
    await waitFor(() => expect(confirm.disabled).toBe(false));
    fireEvent.click(confirm);
    await waitFor(() =>
      expect(writes).toEqual([
        { version: '"42"', body: { model_id: 11, label_map: { car: "车辆" }, expected_endpoint_revision: 19 } },
      ]),
    );

    fireEvent.click(await screen.findByTestId("mzs-model-bound-projects-11"));
    fireEvent.click(await screen.findByTestId("mzs-model-bound-project-unbind-45"));
    const unbind = await screen.findByTestId<HTMLButtonElement>("mzs-model-unbind");
    await waitFor(() => expect(unbind.disabled).toBe(false));
    fireEvent.click(unbind);
    const confirmation = await screen.findByText(/Existing predictions and annotations are kept|历史预测|已有预测/);
    const dialog = confirmation.closest<HTMLElement>('[role="dialog"]')!;
    fireEvent.click(within(dialog).getByRole("button", { name: /^(解除绑定|Unbind)$/ }));
    await waitFor(() => expect(writes[1]).toEqual({ version: '"43"', body: { model_id: null } }));

    proposedLabelMap = {};
    await selectProject();
    fireEvent.click(screen.getByTestId("mzs-model-compat-check"));
    const confirmEmpty = await screen.findByTestId<HTMLButtonElement>("mzs-model-bind-confirm");
    await waitFor(() => expect(confirmEmpty.disabled).toBe(false));
    fireEvent.click(confirmEmpty);
    await waitFor(() =>
      expect(writes[2]).toEqual({
        version: '"44"',
        body: { model_id: 11, label_map: {}, expected_endpoint_revision: 19 },
      }),
    );
  } finally {
    globalThis.fetch = originalFetch;
    client.clear();
    window.localStorage.removeItem("mzs.api.mode");
  }
});

it("normalizes capability casing, shows modes and runtime, and reports check failure reasons", async () => {
  const originalFetch = globalThis.fetch;
  window.localStorage.setItem("mzs.api.mode", "real");
  I18nModule.setLocale("zh-CN");
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  let checked = false;
  globalThis.fetch = (async (input, init) => {
    const path = new URL(String(input), window.location.href).pathname.replace("/api/mzs/v1", "");
    switch (path) {
      case "/me/access":
        return Response.json({ permissions: ["models.view", "models.manage"] });
      case "/models":
        return Response.json({
          count: 1,
          results: [
            {
              id: 11,
              name: "Text classifier",
              adapter: "native_v1",
              model_key: "text-cls",
              model_version: "1.0.0",
              runtime: { provider: "onnxruntime", device: "cpu", arch: "arm64" },
              capabilities: { modalities: ["text"], control_types: ["choices"], modes: ["batch"] },
              health: checked ? "unhealthy" : "healthy",
              checked_at: "2026-12-24T03:00:00Z",
              latency_ms: checked ? 5 : 12,
              bound_project_count: 0,
              enabled: true,
              version: checked ? 2 : 1,
            },
          ],
        });
      case "/models/11/checks":
        expect(init?.method).toBe("POST");
        return Response.json({ check_id: "check-1" }, { status: 202 });
      case "/models/11/checks/check-1":
        checked = true;
        return Response.json({
          check_id: "check-1",
          status: "failed",
          endpoint_revision: 1,
          message: "The service answered HTTP 503.",
        });
      default:
        throw new Error(`Unexpected request: ${path}`);
    }
  }) as typeof fetch;

  try {
    render(
      <QueryClientProvider client={client}>
        <MzsAntProvider>
          <ModelRegistryPage />
        </MzsAntProvider>
      </QueryClientProvider>,
    );
    await screen.findByTestId("mzs-models-table");
    expect(screen.getByText("文本处理")).toBeTruthy();
    expect(screen.getByText("批量")).toBeTruthy();
    expect(screen.queryByText("其他能力")).toBeNull();
    expect(screen.getByText("onnxruntime · cpu · arm64")).toBeTruthy();

    fireEvent.click(screen.getByTestId("mzs-model-check-11"));
    expect(await screen.findByText("连通测试失败")).toBeTruthy();
    expect(await screen.findByText("The service answered HTTP 503.")).toBeTruthy();
    expect(await screen.findByText("失联")).toBeTruthy();
  } finally {
    globalThis.fetch = originalFetch;
    client.clear();
    I18nModule.setLocale(initialLocale);
    window.localStorage.removeItem("mzs.api.mode");
  }
});

it("keeps unavailable models disabled and allows revalidating an already bound project", async () => {
  const originalFetch = globalThis.fetch;
  window.localStorage.setItem("mzs.api.mode", "real");
  I18nModule.setLocale("zh-CN");
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const capabilities = { modalities: ["image"], control_types: ["RectangleLabels"], modes: ["batch"] };
  const requests: string[] = [];
  globalThis.fetch = (async (input, init) => {
    const path = new URL(String(input), window.location.href).pathname.replace("/api/mzs/v1", "");
    requests.push(path);
    switch (path) {
      case "/me/access":
        return Response.json({ permissions: ["models.view", "models.bind", "projects.view", "projects.change"] });
      case "/models":
        return Response.json({
          count: 1,
          results: [
            {
              id: 11,
              name: "Detector",
              adapter: "native_v1",
              model_key: "det",
              model_version: "1.0.0",
              runtime: null,
              capabilities,
              health: "healthy",
              checked_at: "2026-12-24T03:00:00Z",
              latency_ms: 10,
              bound_project_count: 1,
              bound_projects: [{ id: 47, title: "Bound drifted project" }],
              enabled: true,
              version: 1,
            },
          ],
        });
      case "/projects":
        return Response.json({
          count: 3,
          results: [
            { id: 45, title: "Compatible project", version: 1 },
            { id: 46, title: "Text project", version: 1 },
            { id: 47, title: "Bound drifted project", version: 1 },
          ],
        });
      case "/models/11/compatibility": {
        const body = JSON.parse(String(init?.body)) as { project_id: number };
        const compatible = body.project_id === 45;
        return Response.json({
          compatible,
          capabilities,
          issues: compatible
            ? []
            : [{ code: "UNSUPPORTED_MODALITY", message: "The project input modality is not supported by this model." }],
          config_revision: "rev",
          endpoint_revision: 1,
          model_version: "1.0.0",
          proposed_label_map: {},
        });
      }
      case "/projects/46/model-binding":
        return Response.json(null);
      case "/projects/47/model-binding":
        return Response.json({ model_id: 11 });
      default:
        throw new Error(`Unexpected request: ${path}`);
    }
  }) as typeof fetch;

  try {
    render(
      <QueryClientProvider client={client}>
        <MzsAntProvider>
          <ModelRegistryPage />
        </MzsAntProvider>
      </QueryClientProvider>,
    );
    fireEvent.click(await screen.findByTestId("mzs-model-bind-11"));
    const select = await screen.findByTestId("mzs-model-bind-project");
    await waitFor(() =>
      expect(requests).toEqual(
        expect.arrayContaining([
          "/models/11/compatibility",
          "/projects/46/model-binding",
          "/projects/47/model-binding",
        ]),
      ),
    );
    fireEvent.mouseDown(within(select).getByRole("combobox"));
    const optionClass = (node: HTMLElement) => {
      let current: HTMLElement | null = node;
      while (current) {
        if (
          typeof current.className === "string" &&
          current.className.includes("select-item-option") &&
          !current.className.includes("content")
        ) {
          return current.className;
        }
        current = current.parentElement;
      }
      return "";
    };
    const incompatible = await screen.findByText(/Text project（不兼容：/);
    expect(optionClass(incompatible)).toContain("disabled");
    const bound = await screen.findByText(/已绑定该模型：Bound drifted project（可重新校验）/);
    expect(optionClass(bound)).not.toContain("disabled");
    expect(screen.getByText("Compatible project")).toBeTruthy();
  } finally {
    globalThis.fetch = originalFetch;
    client.clear();
    I18nModule.setLocale(initialLocale);
    window.localStorage.removeItem("mzs.api.mode");
  }
});
