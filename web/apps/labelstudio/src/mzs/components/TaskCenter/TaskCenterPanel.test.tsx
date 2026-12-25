import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, renderHook, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import type { ReactNode } from "react";
import type { Job } from "../../types";

const { mzsKeys } = await import("../../api/hooks");
const { resetMock } = await import("../../api");
const { getLocale, setLocale } = await import("../../i18n");
const { TaskCenterPanel, useActiveJobCount } = await import("./TaskCenterPanel");
const { jobResult } = await import("./TaskCenterContent");

const setup = () => {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Number.POSITIVE_INFINITY } },
  });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>
      <MemoryRouter>{children}</MemoryRouter>
    </QueryClientProvider>
  );
  return { client, wrapper };
};

beforeEach(() => {
  window.localStorage.setItem("mzs.api.mode", "mock");
  resetMock();
});

afterEach(() => {
  cleanup();
  window.localStorage.removeItem("mzs.api.mode");
});

it("uses the full server count from the active-state query and hides cached counts when disabled", () => {
  const { client, wrapper } = setup();
  client.setQueryData(mzsKeys.jobs({ state: ["queued", "running", "pausing", "paused", "canceling"], page_size: 1 }), {
    count: 157,
    results: [{ state: "paused" }],
  });
  const { result, rerender } = renderHook(({ enabled }) => useActiveJobCount(enabled), {
    wrapper,
    initialProps: { enabled: true },
  });
  expect(result.current.count).toBe(157);
  rerender({ enabled: false });
  expect(result.current.count).toBe(0);
});

it("resolves typed results and the prelabel project fallback to allowlisted routes", () => {
  const job = { kind: "prelabel", project_id: 45 } as const;
  expect(jobResult(job)?.to).toBe("/projects/45/data");
  expect(jobResult({ ...job, project_id: null, result_ref: { type: "project", id: 92 } })?.to).toBe(
    "/projects/92/data",
  );
  expect(jobResult({ ...job, result_ref: { type: "task", id: 17 } })?.to).toBe("/projects/45/data?task=17");
  expect(jobResult({ ...job, result_ref: { type: "delivery", id: "../outside" } })).toBeNull();
  const unknown = { type: "url", id: "https://example.com" } as unknown as Job["result_ref"];
  expect(jobResult({ ...job, result_ref: unknown })).toBeNull();
});

it("localizes generated job titles while preserving project names, custom titles, and English", async () => {
  const { client, wrapper } = setup();
  const originalLocale = getLocale();
  const project = "R&D in {project} $&";
  const generated = [
    [`Prelabel task 42 in ${project}`, `预标注项目「${project}」中的任务 #42`],
    [`Prelabel selected tasks in ${project}`, `预标注项目「${project}」中选中的任务`],
    [`Prelabel unlabeled_without_prediction tasks in ${project}`, `预标注项目「${project}」中未标注且无预测的任务`],
    [`Prelabel unlabeled tasks in ${project}`, `预标注项目「${project}」中全部未标注任务`],
    [`Prelabel all tasks in ${project}`, `预标注项目「${project}」中全部任务`],
    [`Prelabel 12 imported tasks in ${project}`, `预标注项目「${project}」中的 12 个导入任务`],
  ];
  const custom = [
    { kind: "prelabel", title: `Prelabel priority tasks in ${project}` },
    { kind: "prelabel", title: "Prelabel imagery before review" },
    { kind: "delivery", title: `Prelabel all tasks in ${project}` },
  ];
  const maintenance = { kind: "maintenance", title: `Purge predictions in ${project}` };
  const results = [...generated.map(([title]) => ({ kind: "prelabel", title })), ...custom, maintenance].map(
    (job, index) => ({
      ...job,
      id: String(index),
      number: `JOB-${index}`,
      project_id: 1,
      state: "queued",
      progress: { total: 1, processed: 0, phase: "" },
      allowed_actions: [],
    }),
  );
  client.setQueryData(mzsKeys.jobs({ state: undefined, page_size: 50 }), { count: results.length, results });

  try {
    setLocale("zh-CN");
    render(<TaskCenterPanel />, { wrapper });
    await screen.findByTestId("mzs-job-JOB-0");
    for (const [, localized] of generated) expect(screen.getByText(localized)).toBeTruthy();
    for (const { title } of custom) expect(screen.getByText(title)).toBeTruthy();
    expect(screen.getByText(`项目「${project}」：清理预测`)).toBeTruthy();

    act(() => setLocale("en-US"));
    for (const [index, { title }] of results.entries()) {
      expect(screen.getByTestId(`mzs-job-JOB-${index}`).textContent).toContain(title);
    }
  } finally {
    cleanup();
    setLocale(originalLocale);
  }
});

it("shows project names and links prelabel tasks and project labels to the data page", async () => {
  const { wrapper } = setup();
  render(<TaskCenterPanel />, { wrapper });

  const prelabel = await screen.findByTestId("mzs-job-PL-013");
  expect(await within(prelabel).findByText("工业设备传感器时序异常检测")).toBeTruthy();
  expect(within(prelabel).getByTestId("mzs-job-title-PL-013").getAttribute("href")).toBe("/projects/43/data");
  expect(within(prelabel).getByTestId("mzs-job-project-PL-013").getAttribute("href")).toBe("/projects/43/data");

  const delivery = screen.getByTestId("mzs-job-DL-032");
  expect(await within(delivery).findByText("中文语音转写与音频分类（ASR）")).toBeTruthy();
  expect(within(delivery).getByTestId("mzs-job-result-DL-032").getAttribute("href")).toBe(
    "/deliveries?deliveryId=00000000-0000-4000-8000-000000000032",
  );
});

it("keeps refresh primary and displays item-level prelabel failures in the failed job", async () => {
  const { client, wrapper } = setup();
  const job: Job = {
    id: "JOB-UPSTREAM-FAIL",
    number: "JOB-UPSTREAM-FAIL",
    kind: "prelabel",
    project_id: 45,
    title: "Prelabel all tasks",
    state: "failed",
    progress: { total: 6, processed: 6, succeeded: 0, failed: 6, skipped: 0, phase: "" },
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    version: 1,
    allowed_actions: ["retry", "dismiss"],
    failure_reasons: [{ code: "UPSTREAM_UNREACHABLE", count: 6 }],
  };
  client.setQueryData(mzsKeys.jobs({ state: undefined, page_size: 50 }), { count: 1, results: [job] });

  render(<TaskCenterPanel />, { wrapper });

  expect(await screen.findByTestId("mzs-job-JOB-UPSTREAM-FAIL")).toBeTruthy();
  expect(screen.getByTestId("mzs-job-failure-details-JOB-UPSTREAM-FAIL").textContent).toContain(
    "6 tasks could not reach the upstream inference service",
  );
  const progressCount = screen.getByTestId("mzs-job-JOB-UPSTREAM-FAIL").querySelector(".mzs-job-progress-count");
  expect(progressCount?.textContent).toBe("6/6");
  expect(progressCount).toHaveStyle({ whiteSpace: "nowrap", flexShrink: "0" });
  expect(screen.getByTestId("mzs-jobs-refresh").className).not.toContain("btn-primary");
  expect(screen.getByTestId("mzs-job-JOB-UPSTREAM-FAIL").querySelector(".mzs-job-progress-count")).toHaveStyle({
    whiteSpace: "nowrap",
    flexShrink: "0",
  });
});

it("maps every status filter to its documented server states", async () => {
  const { client, wrapper } = setup();
  const base = (number: string, state: Job["state"]): Job => ({
    id: String(number),
    number,
    kind: "prelabel",
    project_id: null,
    title: number,
    state,
    progress: { total: 2, processed: 1, succeeded: 1, failed: 0, skipped: 0, phase: "inference" },
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    version: 1,
    allowed_actions: [],
  });
  client.setQueryData(mzsKeys.jobs({ state: undefined, page_size: 50 }), {
    count: 1,
    results: [base("JOB-ALL", "succeeded")],
  });
  const filters: Array<{ filter: string; states: Job["state"][]; number: string; state: Job["state"] }> = [
    { filter: "active", states: ["queued", "running", "pausing", "canceling"], number: "JOB-ACTIVE", state: "running" },
    { filter: "paused", states: ["paused"], number: "JOB-PAUSED", state: "paused" },
    { filter: "succeeded", states: ["succeeded"], number: "JOB-SUCCEEDED", state: "succeeded" },
    { filter: "terminal", states: ["canceled"], number: "JOB-CANCELED", state: "canceled" },
    { filter: "failed", states: ["failed", "partial_failed"], number: "JOB-FAILED", state: "partial_failed" },
  ];
  for (const item of filters) {
    client.setQueryData(mzsKeys.jobs({ state: item.states, page_size: 50 }), {
      count: 1,
      results: [base(item.number, item.state)],
    });
  }

  render(<TaskCenterPanel />, { wrapper });
  expect(await screen.findByTestId("mzs-job-JOB-ALL")).toBeTruthy();
  for (const item of filters) {
    fireEvent.click(screen.getByTestId(`mzs-jobs-state-${item.filter}`));
    expect(await screen.findByTestId(`mzs-job-${item.number}`)).toBeTruthy();
    expect(screen.queryByTestId("mzs-job-JOB-ALL")).toBeNull();
  }
});

it("renders only server-allowed actions and requires projects.view for project results", async () => {
  const { client, wrapper } = setup();
  const base = (
    number: string,
    kind: Job["kind"],
    state: Job["state"],
    allowed: Job["allowed_actions"],
    extra: Partial<Job> = {},
  ): Job => ({
    id: number,
    number,
    kind,
    project_id: 45,
    title: number,
    state,
    progress: { total: 2, processed: 1, succeeded: 1, failed: 0, skipped: 0, phase: "inference" },
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    version: 1,
    allowed_actions: allowed,
    ...extra,
  });
  const jobs = [
    base("JOB-RUN", "prelabel", "running", ["pause", "cancel"], { result_ref: { type: "project", id: 45 } }),
    base("JOB-VIEW", "prelabel", "running", []),
    base("JOB-PAUSED", "prelabel", "paused", ["resume", "cancel"]),
    base("JOB-DELIVERY", "delivery", "running", ["cancel"], {
      snapshot_status: "not_captured",
      result_ref: { type: "delivery", id: "00000000-0000-4000-8000-000000000032" },
    }),
    base("JOB-EXPIRED", "delivery", "failed", ["dismiss"], {
      snapshot_status: "expired",
      error_code: "SNAPSHOT_EXPIRED",
      result_ref: { type: "delivery", id: "00000000-0000-4000-8000-000000000028" },
    }),
    base("JOB-SUCCEEDED", "delivery", "succeeded", ["dismiss"]),
  ];
  client.setQueryData(mzsKeys.access, {
    organization_id: 1,
    user_id: 3,
    permissions: ["jobs.view", "projects.view", "prelabel.run", "deliveries.manage"],
    menu_tree: [],
    access_version: 1,
  });
  client.setQueryData(mzsKeys.jobs({ state: undefined, page_size: 50 }), { count: jobs.length, results: jobs });
  render(<TaskCenterPanel />, { wrapper });

  expect(await screen.findByTestId("mzs-job-JOB-RUN")).toBeTruthy();
  expect(screen.getByTestId("mzs-job-pause-JOB-RUN")).toBeTruthy();
  expect(screen.getByTestId("mzs-job-cancel-JOB-RUN")).toBeTruthy();
  expect(screen.queryByTestId("mzs-job-pause-JOB-VIEW")).toBeNull();
  expect(screen.queryByTestId("mzs-job-cancel-JOB-VIEW")).toBeNull();
  expect(screen.getByTestId("mzs-job-resume-JOB-PAUSED")).toBeTruthy();
  expect(screen.queryByTestId("mzs-job-pause-JOB-DELIVERY")).toBeNull();
  expect(screen.queryByTestId("mzs-job-resume-JOB-DELIVERY")).toBeNull();
  expect(screen.getByTestId("mzs-job-cancel-JOB-DELIVERY")).toBeTruthy();
  expect(screen.queryByTestId("mzs-job-retry-JOB-EXPIRED")).toBeNull();
  expect(screen.getByTestId("mzs-job-dismiss-JOB-EXPIRED")).toBeTruthy();
  expect(screen.queryByTestId("mzs-job-retry-JOB-SUCCEEDED")).toBeNull();
  expect(screen.getByTestId("mzs-job-dismiss-JOB-SUCCEEDED")).toBeTruthy();
  expect(screen.getByTestId("mzs-job-result-JOB-RUN").getAttribute("href")).toBe("/projects/45/data");
  expect(screen.getByTestId("mzs-job-title-JOB-RUN").getAttribute("href")).toBe("/projects/45/data");
  expect(screen.queryByTestId("mzs-job-result-JOB-DELIVERY")).toBeNull();
});

it("hides project results when the role cannot view projects", async () => {
  const { client, wrapper } = setup();
  const job: Job = {
    id: "JOB-HIDDEN",
    number: "JOB-HIDDEN",
    kind: "prelabel",
    project_id: 45,
    title: "Pretend task",
    state: "succeeded",
    progress: { total: 1, processed: 1, succeeded: 1, failed: 0, skipped: 0, phase: "inference" },
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    version: 1,
    allowed_actions: [],
  };
  client.setQueryData(mzsKeys.access, {
    organization_id: 1,
    user_id: 3,
    permissions: ["jobs.view", "tasks.view"],
    menu_tree: [],
    access_version: 1,
  });
  client.setQueryData(mzsKeys.jobs({ state: undefined, page_size: 50 }), { count: 1, results: [job] });
  render(<TaskCenterPanel />, { wrapper });

  expect(await screen.findByTestId("mzs-job-JOB-HIDDEN")).toBeTruthy();
  expect(screen.queryByTestId("mzs-job-result-JOB-HIDDEN")).toBeNull();
  expect(screen.getByTestId("mzs-job-title-JOB-HIDDEN").closest("a")).toBeNull();
  expect(screen.getByTestId("mzs-job-project-JOB-HIDDEN").textContent).toBe("#45");
});

it("uses server filters, exposes only allowed actions, and links to the delivery record", async () => {
  const { wrapper } = setup();
  render(<TaskCenterPanel />, { wrapper });

  expect((await screen.findByTestId("mzs-job-result-DL-032")).getAttribute("href")).toBe(
    "/deliveries?deliveryId=00000000-0000-4000-8000-000000000032",
  );
  expect(screen.queryByTestId("mzs-job-MT-031")).toBeNull();
  fireEvent.click(screen.getByTestId("mzs-jobs-state-paused"));
  expect(await screen.findByTestId("mzs-job-PL-013")).toBeTruthy();
  expect(screen.getByTestId("mzs-job-resume-PL-013")).toBeTruthy();
  expect(screen.queryByTestId("mzs-job-retry-PL-013")).toBeNull();
  expect(screen.queryByTestId("mzs-job-DL-032")).toBeNull();
  fireEvent.click(screen.getByTestId("mzs-jobs-state-all"));
  fireEvent.click(screen.getByTestId("mzs-jobs-kind-maintenance"));
  expect(await screen.findByTestId("mzs-job-MT-031")).toBeTruthy();
  expect(screen.queryByTestId("mzs-job-PL-013")).toBeNull();
});
