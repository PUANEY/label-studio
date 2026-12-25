/**
 * 数据管理工具条：快捷筛选在「或」视图下必须拒绝叠加（评审 P0-2），在「且」视图下才写入。
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import assert from "node:assert/strict";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Button, ToastProvider } from "@humansignal/ui";
import { observable, runInAction } from "mobx";
import { mzsKeys } from "../../api/hooks";
import { MzsAntProvider } from "../../ui/theme";
import { MzsDmBar } from "./MzsDmBar";

globalThis.ShadowRoot ??= window.ShadowRoot;
const realFetch = globalThis.fetch;

const QUICK_ID = "filter:tasks:completed_at";

const makeView = (conjunction: string, others: number) => {
  const filters = Array.from({ length: others }).map((_, index) => ({
    id: `other-${index}`,
    filter: { id: "filter:tasks:data.text" },
    setFilter: () => undefined,
    setOperator: () => undefined,
    setValue: () => undefined,
    delete: () => undefined,
  }));

  return {
    id: 1,
    conjunction,
    filters,
    availableFilters: [{ id: QUICK_ID }],
    createFilter: mock(() => {
      filters.push({
        id: "quick",
        filter: { id: QUICK_ID },
        setFilter: () => undefined,
        setOperator: () => undefined,
        setValue: () => undefined,
        delete: () => undefined,
      });
    }),
    save: mock(() => undefined),
    isLockedByManager: false,
    selected: { snapshot: { all: false, included: [] } },
  };
};

const I18nModule = await import("../../i18n");
/** 共享进程里跑多个测试文件：用完恢复初始 locale，避免污染原生英文断言。 */
const initialLocale = I18nModule.getLocale();

const renderBar = async (
  view: ReturnType<typeof makeView>,
  focus?: any,
  project = {},
  onCreateDeliveryOrMode?: ((ids: number[]) => void) | string,
  permissions?: string[],
) => {
  const mode = typeof onCreateDeliveryOrMode === "string" ? onCreateDeliveryOrMode : "explorer";
  const onCreateDelivery = typeof onCreateDeliveryOrMode === "function" ? onCreateDeliveryOrMode : undefined;
  if (mode === "explorer") {
    window.localStorage.setItem("mzs.api.mode", "mock");
    const { resetMock } = await import("../../api");
    resetMock();
  }
  const { setLocale } = await import("../../i18n");
  setLocale("zh-CN");

  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const dm = { store: { mode, currentView: view, project, taskStore: { total: 3 } }, focus };
  if (permissions) queryClient.setQueryData(mzsKeys.access, { permissions });

  const renderTree = () => (
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <MzsAntProvider>
          <div>
            <MzsDmBar dm={dm} projectId={45} projectTitle="测试项目" onCreateDelivery={onCreateDelivery} />
            {dm.store.mode !== "explorer" && (
              <div data-testid="mzs-focus">
                <Button>Native next task</Button>
              </div>
            )}
          </div>
        </MzsAntProvider>
      </ToastProvider>
    </QueryClientProvider>
  );
  return { ...render(renderTree()), dm, renderTree };
};

afterEach(() => {
  globalThis.fetch = realFetch;
  window.localStorage.removeItem("mzs.api.mode");
  I18nModule.setLocale(initialLocale);
});

describe("MzsDmBar 快捷筛选", () => {
  it("uses consistently sized decorative icons for labeling and delivery actions", async () => {
    const view = makeView("and", 0);
    view.selected.snapshot.included.push(4);
    await renderBar(
      view,
      undefined,
      {},
      mock(() => undefined),
      ["projects.view", "deliveries.create", "prelabel.run", "annotations.create"],
    );
    for (const testId of ["mzs-dm-start", "mzs-dm-prelabel", "mzs-dm-create-delivery"]) {
      const icon = (await screen.findByTestId(testId)).querySelector("svg");
      expect(icon?.getAttribute("width")).toBe("16");
      expect(icon?.getAttribute("height")).toBe("16");
      expect(icon?.getAttribute("aria-hidden")).toBe("true");
    }
  });

  it("hands off a detached snapshot of explicitly selected task IDs", async () => {
    const view = makeView("and", 0);
    view.selected.snapshot.included.push(4, "9");
    const create = mock(() => undefined);
    await renderBar(view, undefined, {}, create, ["projects.view", "deliveries.create"]);

    await userEvent.click(await screen.findByTestId("mzs-dm-create-delivery"));
    view.selected.snapshot.included.push(12);
    expect(create).toHaveBeenCalledWith([4, 9]);
  });

  it("offers delivery only for a permitted explicit selection of at most 10000 tasks", async () => {
    const view = makeView("and", 0);
    const create = mock(() => undefined);
    const { rerender, renderTree } = await renderBar(view, undefined, {}, create, [
      "projects.view",
      "deliveries.create",
    ]);
    expect(screen.queryByTestId("mzs-dm-create-delivery")).toBeNull();

    view.selected.snapshot = { all: true, included: [1] };
    rerender(renderTree());
    expect(screen.queryByTestId("mzs-dm-create-delivery")).toBeNull();

    view.selected.snapshot = { all: false, included: Array.from({ length: 10000 }, (_, i) => i + 1) };
    const allowed = await renderBar(view, undefined, {}, create, ["projects.view", "deliveries.create"]);
    expect(await screen.findByTestId("mzs-dm-create-delivery")).toBeTruthy();
    view.selected.snapshot.included.push(10001);
    allowed.unmount();
    await renderBar(view, undefined, {}, create, ["projects.view", "deliveries.create"]);
    expect(screen.queryByTestId("mzs-dm-create-delivery")).toBeNull();
  });

  it("hides delivery without the capability", async () => {
    const view = makeView("and", 0);
    view.selected.snapshot.included.push(4);
    await renderBar(
      view,
      undefined,
      {},
      mock(() => undefined),
      ["tasks.view"],
    );
    expect(screen.queryByTestId("mzs-dm-create-delivery")).toBeNull();
  });

  it("shows project-wide progress even when the user's queue is empty and the view is filtered", async () => {
    await renderBar(makeView("and", 0), undefined, { task_count: 18, finished_task_number: 10, queue_done: 0 });

    expect(screen.getByTestId("mzs-dm-stats").textContent).toContain("10/18");
  });

  it("refuses to append the status filter to an OR view that already has filters", async () => {
    const view = makeView("or", 1);
    await renderBar(view);

    await userEvent.click(await screen.findByTestId("mzs-dm-filter-unlabeled"));

    // 测试环境下 useToast 返回 null，这里只断言行为：不得静默追加筛选。
    expect(view.createFilter).not.toHaveBeenCalled();
    expect(view.save).not.toHaveBeenCalled();
  });

  it("accepts a second filter choice immediately after the first click", async () => {
    const view = makeView("and", 0);
    await renderBar(view);
    await userEvent.click(await screen.findByTestId("mzs-dm-filter-labeled"));
    const remove = mock(() => undefined);
    view.filters[0].delete = remove;
    await userEvent.click(screen.getByTestId("mzs-dm-filter-all"));
    expect(remove).toHaveBeenCalledTimes(1);
  });

  it("writes the status filter into an AND view", async () => {
    const view = makeView("and", 1);
    await renderBar(view);

    await userEvent.click(await screen.findByTestId("mzs-dm-filter-unlabeled"));

    expect(view.createFilter).toHaveBeenCalledTimes(1);
    expect(view.save).toHaveBeenCalledTimes(1);
  });

  it("allows the status filter on an OR view without other filters", async () => {
    const view = makeView("or", 0);
    await renderBar(view);

    await userEvent.click(await screen.findByTestId("mzs-dm-filter-labeled"));

    expect(view.createFilter).toHaveBeenCalledTimes(1);
  });

  it("replays a prediction refresh after focus busy settles", async () => {
    const focus = {
      task: { id: 11 },
      generation: 1,
      taskGeneration: 1,
      busy: false,
      refreshPredictions: mock(async () => undefined),
    };
    const view = makeView("and", 0);
    const rendered = await renderBar(view, focus);
    assert.equal(focus.refreshPredictions.mock.calls.length, 1);

    focus.busy = true;
    rendered.rerender(rendered.renderTree());
    focus.busy = false;
    focus.taskGeneration = 2;
    rendered.rerender(rendered.renderTree());

    await waitFor(() => assert.equal(focus.refreshPredictions.mock.calls.length, 2));
  });
});

const renderEditor = async () => {
  window.localStorage.setItem("mzs.api.mode", "real");
  const previews: unknown[] = [];
  const submitted: Array<{ path: string; body: unknown; finish: (response: Response) => void }> = [];
  const jobs: string[] = [];
  globalThis.fetch = (async (input, init) => {
    const path = String(input);
    if (path.endsWith("/me/access")) return Response.json({ permissions: ["prelabel.run"] });
    if (path.endsWith("/prelabel-policy")) return Response.json({ enabled: true, version: 1, trigger: "manual" });
    if (path.endsWith("/preview")) {
      previews.push(JSON.parse(String(init?.body)));
      return Response.json({ selected: 1, eligible: 1, policy_version: 1 });
    }
    if (path.endsWith("/prelabels")) {
      return new Promise<Response>((finish) => submitted.push({ path, body: JSON.parse(String(init?.body)), finish }));
    }
    if (path.includes("/jobs/")) {
      jobs.push(path);
      return Response.json({ id: path.split("/").at(-1), state: "succeeded" });
    }
    throw new Error(`Unexpected request: ${path}`);
  }) as typeof fetch;
  const focus = observable.object(
    {
      task: { id: 11 },
      generation: 1,
      taskGeneration: 1,
      busy: false,
      refreshPredictions: mock(async () => undefined),
    },
    {},
    { deep: false },
  );
  return { ...(await renderBar(makeView("and", 0), focus, {}, "labeling")), focus, previews, submitted, jobs };
};

const openEditorPrelabel = async () => {
  const entry = await screen.findByTestId("mzs-dm-editor-prelabel");
  expect(screen.getByTestId("mzs-focus").contains(entry)).toBe(true);
  expect(screen.getByRole("button", { name: "Native next task" })).toBeTruthy();
  expect(screen.queryByTestId("mzs-dm-bar")).toBeNull();
  fireEvent.click(entry);
  const submit = await screen.findByTestId<HTMLButtonElement>("mzs-prelabel-submit");
  await waitFor(() => expect(submit.disabled).toBe(false));
  return submit;
};

it("submits manual AI only for the focused task and refreshes predictions on completion", async () => {
  const { focus, previews, submitted, jobs } = await renderEditor();
  fireEvent.click(await openEditorPrelabel());
  expect(previews).toEqual([{ scope: "selected", task_ids: [11], overwrite: true }]);
  await waitFor(() => expect(submitted).toHaveLength(1));
  expect(submitted[0].path.endsWith("/projects/45/tasks/11/prelabels")).toBe(true);
  expect(submitted[0].body).toEqual({ reason: "manual" });
  await act(async () => submitted[0].finish(Response.json({ id: "current", number: "PL-1" }, { status: 202 })));
  await waitFor(() => expect(focus.refreshPredictions).toHaveBeenCalledTimes(2));
  expect(jobs).toHaveLength(1);
});

it("closes on navigation and ignores a late submission response after returning to the same task", async () => {
  const { focus, submitted, jobs } = await renderEditor();
  fireEvent.click(await openEditorPrelabel());
  await waitFor(() => expect(submitted).toHaveLength(1));
  act(() =>
    runInAction(() => {
      focus.generation++;
      focus.busy = true;
    }),
  );
  await waitFor(() => expect(screen.queryByTestId("mzs-prelabel-modal")).toBeNull());

  act(() =>
    runInAction(() => {
      focus.busy = false;
    }),
  );
  await openEditorPrelabel();
  const refreshes = focus.refreshPredictions.mock.calls.length;
  await act(async () => submitted[0].finish(Response.json({ id: "stale", number: "PL-1" }, { status: 202 })));
  expect(jobs).toHaveLength(0);
  expect(focus.refreshPredictions).toHaveBeenCalledTimes(refreshes);
  expect(screen.queryByTestId("mzs-prelabel-modal")).toBeTruthy();

  act(() =>
    runInAction(() => {
      focus.task = { id: 12 };
      focus.taskGeneration++;
    }),
  );
  await waitFor(() => expect(screen.queryByTestId("mzs-prelabel-modal")).toBeNull());
});
