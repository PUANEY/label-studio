import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, renderHook, screen } from "@testing-library/react";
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
