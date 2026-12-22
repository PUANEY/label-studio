import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MzsAntProvider } from "../../ui/theme";

globalThis.location ??= window.location;
globalThis.ShadowRoot ??= window.ShadowRoot;

const auth = await import("@humansignal/core/providers/AuthProvider");
const api = await import("../../api");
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
        return Response.json({ results: [{ id: 11, name: "Detector", version: 3, health: "healthy", capabilities }] });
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

    await selectProject();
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
