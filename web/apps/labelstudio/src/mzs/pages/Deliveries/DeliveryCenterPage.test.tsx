import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ToastProvider } from "@humansignal/ui";
import { MemoryRouter, useLocation } from "react-router-dom";

globalThis.location ??= window.location;

const auth = await import("@humansignal/core/providers/AuthProvider");
const api = await import("../../api");
const { mzsKeys } = await import("../../api/hooks");
const { mockServer } = await import("../../api/mock/store");
const { getLocale, setLocale, t } = await import("../../i18n");
const { MOCK_DELIVERIES, MOCK_JOBS } = await import("../../api/mock/seed");
const { DeliveryDetail } = await import("./DeliveryDetail");
const { DeliveryCenterPage } = await import("./DeliveryCenterPage");
const [first, later] = MOCK_DELIVERIES;
const modalId = "mzs-delivery-detail-modal";
const initialLocale = getLocale();
const queuedId = "00000000-0000-4000-8000-000000000027";
const expiredId = "00000000-0000-4000-8000-000000000028";

const Location = () => <output data-testid="location">{useLocation().search}</output>;

const renderWithClient = (client: QueryClient, search: string, scenario: "admin" | "annotator" = "admin") => {
  api.setMockScenario(scenario);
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

const renderPage = (search: string, scenario: "admin" | "annotator" = "admin") => {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Number.POSITIVE_INFINITY } },
  });
  // The linked record exists in the mock API, but is outside the cached first page.
  client.setQueryData(mzsKeys.deliveries({ page: 1, page_size: 20 }), { count: 21, results: [first] });
  return renderWithClient(client, search, scenario);
};

const renderFullPage = (
  search = "",
  prepare?: (client: QueryClient) => void,
  scenario: "admin" | "annotator" = "admin",
) => {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Number.POSITIVE_INFINITY } },
  });
  prepare?.(client);
  return renderWithClient(client, search, scenario);
};

const searchParam = (name: string) => new URLSearchParams(screen.getByTestId("location").textContent ?? "").get(name);

const chooseOption = async (comboboxName: string, optionText: string) => {
  const select = screen.getByRole("combobox", { name: comboboxName });
  fireEvent.mouseDown(select);
  await userEvent.click(await screen.findByText(optionText, { selector: ".ant-select-item-option-content" }));
};

beforeEach(() => {
  spyOn(auth, "useAuth").mockReturnValue({ user: { id: 3 }, isLoading: false } as never);
  window.localStorage.setItem("mzs.api.mode", "mock");
  setLocale("zh-CN");
  api.resetMock();
});

afterEach(() => {
  api.resetMock();
  window.localStorage.removeItem("mzs.api.mode");
  setLocale(initialLocale);
});

it("opens a linked delivery outside the first page and updates the URL on close and row selection", async () => {
  renderPage(`?source=tasks&deliveryId=${later.id}`);

  const modal = await screen.findByTestId(modalId);
  expect(await within(modal).findByText(later.name)).toBeTruthy();
  expect(screen.queryByTestId(`mzs-delivery-detail-${later.number}`)).toBeNull();
  fireEvent.click(screen.getByTestId("mzs-delivery-detail-close"));
  await waitFor(() => expect(screen.queryByTestId(modalId)).toBeNull());
  expect(screen.getByTestId("location").textContent).toBe("?source=tasks");

  fireEvent.click(await screen.findByTestId(`mzs-delivery-detail-${first.number}`));
  expect(await within(await screen.findByTestId(modalId)).findByText(first.name)).toBeTruthy();
  expect(screen.getByTestId("location").textContent).toBe(`?source=tasks&deliveryId=${first.id}`);
});

it("does not request a linked delivery without deliveries.view", async () => {
  const client = renderPage(`?deliveryId=${later.id}`, "annotator");

  expect(await screen.findByTestId("mzs-no-permission")).toBeTruthy();
  expect(screen.queryByTestId(modalId)).toBeNull();
  expect(client.getQueryState(mzsKeys.delivery(later.id))?.fetchStatus ?? "idle").toBe("idle");
  expect(client.getQueryState(mzsKeys.delivery(later.id))?.errorUpdateCount ?? 0).toBe(0);
});

it("shows an error for a linked record the detail API cannot return", async () => {
  const missingId = "00000000-0000-4000-8000-000000000099";
  renderPage(`?deliveryId=${missingId}`);

  const modal = await screen.findByTestId(modalId);
  expect(await within(modal).findByText(t("error.NOT_FOUND"))).toBeTruthy();
  expect(within(modal).queryByText(first.name)).toBeNull();
});

it("filters deliveries by search text, project, format and status through the URL", async () => {
  renderFullPage();

  expect(await screen.findByTestId("mzs-delivery-detail-DL-032")).toBeTruthy();
  expect(screen.getByTestId("mzs-delivery-detail-DL-030")).toBeTruthy();

  const search = screen.getByTestId("mzs-delivery-search");
  await userEvent.type(search, "verify3");
  expect(searchParam("q")).toBe("verify3");
  expect(await screen.findByTestId("mzs-delivery-detail-DL-031")).toBeTruthy();
  expect(screen.getByTestId("mzs-delivery-detail-DL-030")).toBeTruthy();
  await waitFor(() => expect(screen.queryByTestId("mzs-delivery-detail-DL-032")).toBeNull());

  await userEvent.clear(search);
  expect(await screen.findByTestId("mzs-delivery-detail-DL-032")).toBeTruthy();

  await chooseOption(t("deliveries.column.project"), "中文语音转写与音频分类（ASR）");
  expect(searchParam("project")).toBe("40");
  await waitFor(() => expect(screen.queryByTestId("mzs-delivery-detail-DL-030")).toBeNull());
  expect(screen.getByTestId("mzs-delivery-detail-DL-032")).toBeTruthy();
  expect(screen.getByTestId("mzs-delivery-detail-DL-027")).toBeTruthy();

  await chooseOption(t("deliveries.column.format"), "ASR_MANIFEST");
  expect(searchParam("format")).toBe("ASR_MANIFEST");

  await chooseOption(t("common.status"), "已完成");
  expect(searchParam("status")).toBe("succeeded");
  expect(await screen.findByTestId("mzs-delivery-detail-DL-032")).toBeTruthy();
  expect(screen.getByTestId("mzs-delivery-detail-DL-031")).toBeTruthy();
  await waitFor(() => expect(screen.queryByTestId("mzs-delivery-detail-DL-029")).toBeNull());
});

it("shows package and manifest size, SHA-256 and download links in the detail drawer", async () => {
  renderFullPage(`?deliveryId=${first.id}`);

  const detail = (
    await mockServer.handle<{
      package: { filename: string; checksum: { value: string } };
      manifest: { filename: string; checksum: { value: string } };
    }>("GET", `/deliveries/${first.id}`)
  ).data;
  const modal = await screen.findByTestId(modalId);
  expect(await within(modal).findByText(first.name)).toBeTruthy();

  const pkg = within(modal).getByTestId("mzs-delivery-detail-package");
  const manifest = within(modal).getByTestId("mzs-delivery-detail-manifest");
  expect(pkg.getAttribute("href")).toBe(`/api/mzs/v1/deliveries/${first.id}/files/package`);
  expect(pkg.getAttribute("download")).toBe(detail.package.filename);
  expect(manifest.getAttribute("href")).toBe(`/api/mzs/v1/deliveries/${first.id}/files/manifest`);
  expect(manifest.getAttribute("download")).toBe(detail.manifest.filename);
  expect(within(modal).getByText(new RegExp(detail.package.filename))).toBeTruthy();
  expect(within(modal).getByText(new RegExp(detail.manifest.filename))).toBeTruthy();
  expect(within(modal).getByText(new RegExp(detail.package.checksum.value))).toBeTruthy();
  expect(within(modal).getByText(new RegExp(detail.manifest.checksum.value))).toBeTruthy();
});

it("hides download and manage actions without those capabilities while keeping view metadata visible", async () => {
  const detail = (await mockServer.handle<Record<string, unknown>>("GET", `/deliveries/${first.id}`)).data;
  const job = MOCK_JOBS.find((item) => item.id === first.job_id);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Number.POSITIVE_INFINITY } },
  });
  client.setQueryData(mzsKeys.delivery(first.id), detail);
  client.setQueryData(mzsKeys.job(first.job_id), job);
  render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <DeliveryDetail
          id={first.id}
          canDownload={false}
          canManage={false}
          projectLabel={() => "Audio"}
          onClose={() => undefined}
          onDelete={() => undefined}
          onUpdate={() => undefined}
        />
      </ToastProvider>
    </QueryClientProvider>,
  );

  const modal = await screen.findByTestId(modalId);
  expect(await within(modal).findByText(first.name)).toBeTruthy();
  expect(within(modal).getByText(first.number, { selector: ".ant-descriptions-item-content" })).toBeTruthy();
  expect(within(modal).queryByTestId("mzs-delivery-detail-package")).toBeNull();
  expect(within(modal).queryByTestId("mzs-delivery-detail-manifest")).toBeNull();
  expect(within(modal).queryByRole("button", { name: t("deliveries.cancel") })).toBeNull();
  expect(within(modal).queryByRole("button", { name: /删\s*除/ })).toBeNull();
});

it("cancels a running delivery and retries a canceled one with the current job version", async () => {
  const delivery = MOCK_DELIVERIES.find((item) => item.id === queuedId);
  const job = MOCK_JOBS.find((item) => item.id === queuedId);
  const actions: { body: unknown; ifMatch?: number | string; idempotencyKey?: string }[] = [];
  const originalHandle = mockServer.handle.bind(mockServer);
  const handle = spyOn(mockServer, "handle").mockImplementation(async (method, path, options = {}) => {
    if (method === "POST" && path.endsWith("/actions")) {
      actions.push({ body: options.body, ifMatch: options.ifMatch, idempotencyKey: options.idempotencyKey });
    }
    return originalHandle(method, path, options);
  });
  try {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Number.POSITIVE_INFINITY } },
    });
    client.setQueryData(mzsKeys.delivery(queuedId), delivery);
    client.setQueryData(mzsKeys.job(queuedId), job);
    render(
      <QueryClientProvider client={client}>
        <ToastProvider>
          <DeliveryDetail
            id={queuedId}
            canDownload
            canManage
            projectLabel={() => "Audio"}
            onClose={() => undefined}
            onDelete={() => undefined}
            onUpdate={() => undefined}
          />
        </ToastProvider>
      </QueryClientProvider>,
    );

    const modal = await screen.findByTestId(modalId);
    expect(await within(modal).findByText("verify-asr")).toBeTruthy();
    const cancel = await within(modal).findByTestId("mzs-delivery-cancel-DL-027");
    expect(within(modal).queryByTestId("mzs-delivery-retry-DL-027")).toBeNull();
    expect(within(modal).queryByTestId("mzs-delivery-detail-package")).toBeNull();
    expect(within(modal).queryByTestId("mzs-delivery-detail-manifest")).toBeNull();

    fireEvent.click(cancel);
    const retry = await within(modal).findByTestId("mzs-delivery-retry-DL-027");
    expect(within(modal).queryByTestId("mzs-delivery-cancel-DL-027")).toBeNull();

    fireEvent.click(retry);
    await waitFor(() => expect(actions).toHaveLength(2));
    expect(actions[0]).toMatchObject({ body: { action: "cancel" }, ifMatch: 1 });
    expect(actions[1]).toMatchObject({ body: { action: "retry" }, ifMatch: 2 });
    expect(actions[1].idempotencyKey).toBeTruthy();
  } finally {
    handle.mockRestore();
  }
});

it("explains an expired snapshot instead of offering an invalid retry", async () => {
  renderFullPage(`?deliveryId=${expiredId}`);

  const modal = await screen.findByTestId(modalId);
  expect(await within(modal).findByTestId("mzs-delivery-error")).toBeTruthy();
  expect(within(modal).getAllByText(t("error.SNAPSHOT_EXPIRED")).length).toBeGreaterThan(0);
  expect(within(modal).queryByTestId("mzs-delivery-retry-DL-028")).toBeNull();
  expect(within(modal).getByRole("button", { name: /删\s*除/ })).toBeTruthy();
});

it("shows SOURCE_CHANGED with a rebuild prompt for a failed delivery", async () => {
  const id = "00000000-0000-4000-8000-000000000098";
  const jobId = "00000000-0000-4000-8000-000000000097";
  renderFullPage(`?deliveryId=${id}`, (client) => {
    client.setQueryData(mzsKeys.delivery(id), {
      id,
      number: "DL-098",
      name: "source changed",
      project_id: 45,
      format: "YOLO_WITH_IMAGES",
      task_count: 2,
      status: "failed",
      snapshot_status: "available",
      job_id: jobId,
      created_at: "2026-12-12T09:00:00+08:00",
    });
    client.setQueryData(mzsKeys.job(jobId), {
      id: jobId,
      number: "DL-098",
      kind: "delivery",
      project_id: 45,
      title: "source changed",
      state: "failed",
      snapshot_status: "available",
      progress: { total: 2, processed: 0, succeeded: 0, failed: 2, skipped: 0, phase: "convert" },
      created_at: "2026-12-12T09:00:00+08:00",
      updated_at: "2026-12-12T09:01:00+08:00",
      version: 3,
      allowed_actions: ["dismiss"],
      error_code: "SOURCE_CHANGED",
    });
  });

  const modal = await screen.findByTestId(modalId);
  expect(await within(modal).findByText("素材源已变化，请核查后新建交付")).toBeTruthy();
  expect(within(modal).getByText("错误码 SOURCE_CHANGED")).toBeTruthy();
  expect(within(modal).queryByTestId("mzs-delivery-retry-DL-098")).toBeNull();
});

it("requires confirmation before deleting a terminal delivery and hides delete for active records", async () => {
  renderFullPage();

  expect(await screen.findByTestId("mzs-delivery-detail-DL-032")).toBeTruthy();
  expect(screen.getByTestId("mzs-delivery-delete-DL-028")).toBeTruthy();
  expect(screen.queryByTestId("mzs-delivery-delete-DL-029")).toBeNull();

  fireEvent.click(screen.getByTestId("mzs-delivery-delete-DL-032"));
  const dialog = await screen.findByRole("dialog");
  expect(
    within(dialog).getByText(new RegExp(t("deliveries.deleteConfirm", { name: "verify4-ASR_MANIFEST" }))),
  ).toBeTruthy();
  fireEvent.click(within(dialog).getByRole("button", { name: /删\s*除/ }));

  await waitFor(() => expect(screen.queryByTestId("mzs-delivery-detail-DL-032")).toBeNull());
  expect(await screen.findByText(t("deliveries.deleted", { number: "DL-032" }))).toBeTruthy();
});
