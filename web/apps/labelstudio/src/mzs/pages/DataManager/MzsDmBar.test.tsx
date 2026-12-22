/**
 * 数据管理工具条：快捷筛选在「或」视图下必须拒绝叠加（评审 P0-2），在「且」视图下才写入。
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import assert from "node:assert/strict";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ToastProvider } from "@humansignal/ui";
import { mzsKeys } from "../../api/hooks";
import { MzsDmBar } from "./MzsDmBar";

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
    selected: { snapshot: { all: false, included: [] as (number | string)[] } },
  };
};

const I18nModule = await import("../../i18n");
/** 共享进程里跑多个测试文件：用完恢复初始 locale，避免污染原生英文断言。 */
const initialLocale = I18nModule.getLocale();

const renderBar = async (
  view: ReturnType<typeof makeView>,
  focus?: any,
  project = {},
  onCreateDelivery?: (ids: number[]) => void,
  permissions?: string[],
) => {
  window.localStorage.setItem("mzs.api.mode", "mock");
  const { resetMock } = await import("../../api");
  resetMock();
  const { setLocale } = await import("../../i18n");
  setLocale("zh-CN");

  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const dm = { store: { mode: "explorer", currentView: view, project, taskStore: { total: 3 } }, focus };
  if (permissions) queryClient.setQueryData(mzsKeys.access, { permissions });

  const renderTree = () => (
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <MzsDmBar dm={dm} projectId={45} projectTitle="测试项目" onCreateDelivery={onCreateDelivery} />
      </ToastProvider>
    </QueryClientProvider>
  );
  return { ...render(renderTree()), dm, renderTree };
};

describe("MzsDmBar 快捷筛选", () => {
  afterEach(() => {
    window.localStorage.removeItem("mzs.api.mode");
    I18nModule.setLocale(initialLocale);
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
