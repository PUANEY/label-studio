import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { ToastProvider } from "@humansignal/ui";
import { MemoryRouter, useLocation } from "react-router-dom";

globalThis.location ??= window.location;

const auth = await import("@humansignal/core/providers/AuthProvider");
const api = await import("../../api");
const { mzsKeys } = await import("../../api/hooks");
const { t } = await import("../../i18n");
const { MOCK_DELIVERIES } = await import("../../api/mock/seed");
const { DeliveryCenterPage } = await import("./DeliveryCenterPage");
const [first, later] = MOCK_DELIVERIES;
const modalId = "mzs-delivery-detail-modal";

const Location = () => <output data-testid="location">{useLocation().search}</output>;

const renderPage = (search: string, scenario: "admin" | "annotator" = "admin") => {
  api.setMockScenario(scenario);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Number.POSITIVE_INFINITY } },
  });
  // The linked record exists in the mock API, but is outside the cached first page.
  client.setQueryData(mzsKeys.deliveries({ page: 1, page_size: 20 }), { count: 21, results: [first] });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[`/deliveries${search}`]}>
        <ToastProvider>
          <DeliveryCenterPage />
        </ToastProvider>
        <Location />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return client;
};

beforeEach(() => {
  spyOn(auth, "useAuth").mockReturnValue({ user: { id: 3 }, isLoading: false } as never);
  window.localStorage.setItem("mzs.api.mode", "mock");
  api.resetMock();
});

afterEach(() => {
  api.resetMock();
  window.localStorage.removeItem("mzs.api.mode");
});

it("opens a linked delivery outside the first page and updates the URL on close and row selection", async () => {
  renderPage(`?source=tasks&delivery_id=${later.id}`);

  const modal = await screen.findByTestId(modalId);
  expect(await within(modal).findByText(later.name)).toBeTruthy();
  expect(screen.queryByTestId(`mzs-delivery-detail-${later.number}`)).toBeNull();
  fireEvent.click(within(modal).getByTestId("mzs-delivery-detail-close"));
  await waitFor(() => expect(screen.queryByTestId(modalId)).toBeNull());
  expect(screen.getByTestId("location").textContent).toBe("?source=tasks");

  fireEvent.click(await screen.findByTestId(`mzs-delivery-detail-${first.number}`));
  expect(await within(await screen.findByTestId(modalId)).findByText(first.name)).toBeTruthy();
  expect(screen.getByTestId("location").textContent).toBe(`?source=tasks&delivery_id=${first.id}`);
});

it("does not request a linked delivery without deliveries.view", async () => {
  const client = renderPage(`?delivery_id=${later.id}`, "annotator");

  expect(await screen.findByTestId("mzs-no-permission")).toBeTruthy();
  expect(screen.queryByTestId(modalId)).toBeNull();
  expect(client.getQueryState(mzsKeys.delivery(later.id))?.fetchStatus ?? "idle").toBe("idle");
  expect(client.getQueryState(mzsKeys.delivery(later.id))?.errorUpdateCount ?? 0).toBe(0);
});

it("shows an error for a linked record the detail API cannot return", async () => {
  const missingId = "00000000-0000-4000-8000-000000000099";
  renderPage(`?delivery_id=${missingId}`);

  const modal = await screen.findByTestId(modalId);
  expect(await within(modal).findByText(t("state.error.title"))).toBeTruthy();
  expect(within(modal).queryByText(first.name)).toBeNull();
});
