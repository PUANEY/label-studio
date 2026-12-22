import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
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
