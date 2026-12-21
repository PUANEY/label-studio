import { describe, expect, it, mock } from "bun:test";
import { FocusNavigation } from "../focus-navigation";

function setup() {
  const annotation = {
    needsDraftSave: () => true,
    history: { undoIdx: 2 },
    pauseAutosave: mock(),
    startAutosave: mock(),
    saveDraftImmediatelyWithResults: mock(async () => ({ id: 8, $meta: { status: 201 } })),
  };
  const tasks = {
    list: [{ id: 9 }, { id: 2 }, { id: 5 }],
    selected: { id: 9 },
    applyTaskSnapshot: mock((data) => data),
    setSelected: mock(),
  };
  const wrapper = {
    task: tasks.selected,
    currentAnnotation: annotation,
    lsf: { annotationStore: { annotations: [annotation] }, setFlags: mock() },
    presentFocusTask: mock((_task, _target, commit) => commit(wrapper)),
  };
  const dm = {
    mode: "labeling",
    store: { taskStore: tasks, closeLabeling: mock() },
    invoke: mock(),
    lsf: wrapper,
    apiCall: mock(async (_, { taskID }) => ({ id: taskID, data: {}, annotations: [{ id: 27, result: [] }] })),
  };
  const focus = new FocusNavigation(dm);
  return { annotation, tasks, wrapper, dm, focus };
}

describe("focused labeling", () => {
  it("opens only after the complete task arrives and preserves list query parameters", async () => {
    const { dm, focus, tasks, wrapper } = setup();
    dm.mode = "explorer";
    dm.lsf = null;
    dm.setMode = mock();
    window.history.replaceState(null, "", "?tab=7&page=2&sort=id&filter=done");
    const opening = focus.request({ id: 2 });
    expect(dm.setMode).not.toHaveBeenCalled();
    await Promise.resolve();
    await Promise.resolve();
    expect(tasks.setSelected).not.toHaveBeenCalled();
    dm.lsf = wrapper;
    focus.initial.commit(wrapper);
    focus.initial.resolve();
    await opening;
    expect(dm.setMode).toHaveBeenCalledWith("labeling");
    expect(tasks.setSelected).toHaveBeenCalledWith(expect.objectContaining({ id: 2 }));
    expect(window.location.search).toContain("tab=7&page=2&sort=id&filter=done&task=2");
    window.history.replaceState(null, "", "/");
  });

  it("leaves the list selected and its URL unchanged when first mount fails", async () => {
    const { dm, focus, tasks } = setup();
    dm.mode = "explorer";
    dm.lsf = null;
    dm.setMode = mock((mode) => {
      if (mode === "labeling") focus.initial.reject(new Error("invalid configuration"));
    });
    const url = window.location.href;
    expect(await focus.request({ id: 2 })).toBe(false);
    expect(dm.setMode).toHaveBeenLastCalledWith("explorer");
    expect(tasks.setSelected).not.toHaveBeenCalled();
    expect(window.location.href).toBe(url);
    expect(focus.busy).toBe(false);
  });

  it("does not commit a queue response after the editor was replaced", async () => {
    const { focus, dm, wrapper, tasks, annotation } = setup();
    dm.isLabelStream = true;
    annotation.needsDraftSave = () => false;
    const pending = Promise.withResolvers();
    tasks.loadNextTask = mock(() => pending.promise);
    const request = focus.request({ queue: true });
    dm.lsf = { ...wrapper };
    pending.resolve({ id: 2, data: {} });
    await request;
    expect(tasks.loadNextTask).toHaveBeenCalledWith({ stage: true, select: false });
    expect(tasks.setSelected).not.toHaveBeenCalled();
    expect(wrapper.presentFocusTask).not.toHaveBeenCalled();
  });

  it("keeps stream history separate from the task list", () => {
    const { focus, dm, wrapper } = setup();
    dm.isLabelStream = true;
    wrapper.lsf.taskHistory = [{ taskId: 9 }, { taskId: 81, annotationId: "50" }];
    expect(focus.neighbor(-1)).toBeFalsy();
    expect(focus.neighbor(1)).toMatchObject({ id: 81, annotation: "50" });
  });

  it("does not navigate when the edit changes while saving", async () => {
    const { focus, wrapper, annotation } = setup();
    annotation.history.history = [0, 1, 2];
    annotation.saveDraftImmediatelyWithResults.mockImplementationOnce(async () => {
      annotation.history.undoIdx--;
      return { id: 7, $meta: { status: 201 } };
    });
    const pending = focus.move(1);
    focus.choose("save");
    await pending;
    expect(wrapper.presentFocusTask).not.toHaveBeenCalled();
  });

  it("cancels a close without changing the task, saving or losing history", async () => {
    const { focus, dm, annotation } = setup();
    const pending = focus.leave();
    expect(focus.prompt).toBeTruthy();
    focus.choose("keep");
    await pending;
    expect(dm.store.closeLabeling).not.toHaveBeenCalled();
    expect(annotation.saveDraftImmediatelyWithResults).not.toHaveBeenCalled();
    expect(annotation.history.undoIdx).toBe(2);
    expect(annotation.startAutosave).toHaveBeenCalled();
  });

  it("discards local edits without re-saving on teardown or deleting saved drafts", async () => {
    const { focus, dm, annotation } = setup();
    annotation.draftId = 42;
    const pending = focus.leave();
    focus.choose("discard");
    await pending;
    expect(annotation.pauseAutosave).toHaveBeenCalled();
    expect(annotation.saveDraftImmediatelyWithResults).not.toHaveBeenCalled();
    expect(dm.apiCall).not.toHaveBeenCalled();
    expect(dm.store.closeLabeling).toHaveBeenCalledWith({ focusApproved: true });
  });

  for (const failure of [{ $meta: { status: 503 } }, { $meta: { status: 201 } }, {}, { error: true }, null]) {
    it(`refuses unverified draft ${JSON.stringify(failure)} and allows retry`, async () => {
      const { focus, dm, wrapper, annotation } = setup();
      annotation.saveDraftImmediatelyWithResults.mockResolvedValueOnce(failure);
      const first = focus.move(1);
      focus.choose("save");
      await first;
      expect(dm.apiCall).not.toHaveBeenCalled();
      expect(wrapper.task.id).toBe(9);
      expect(annotation.startAutosave).toHaveBeenCalled();
      const retry = focus.move(1);
      focus.choose("save");
      await retry;
      expect(wrapper.task.id).toBe(2);
      expect(wrapper.presentFocusTask).toHaveBeenCalledTimes(1);
    });
  }

  it("does not change selection or lose local edits on a failed destination GET", async () => {
    const { focus, dm, wrapper, annotation, tasks } = setup();
    dm.apiCall.mockResolvedValueOnce({ $meta: { status: 404 }, error: true });
    const pending = focus.move(1);
    focus.choose("discard");
    await pending;
    expect(tasks.applyTaskSnapshot).not.toHaveBeenCalled();
    expect(tasks.setSelected).not.toHaveBeenCalled();
    expect(wrapper.presentFocusTask).not.toHaveBeenCalled();
    expect(annotation.startAutosave).toHaveBeenCalled();
  });

  it("ignores stale results and moves in visible order, not numeric order", async () => {
    const { focus, dm, wrapper, annotation } = setup();
    annotation.needsDraftSave = () => false;
    const first = Promise.withResolvers();
    dm.apiCall.mockReturnValueOnce(first.promise);
    const pending = focus.move(1);
    await Promise.resolve();
    const latest = focus.move(1);
    first.resolve({ id: 2, data: {} });
    await Promise.all([pending, latest]);
    expect(wrapper.task.id).toBe(5);
    expect(wrapper.presentFocusTask).toHaveBeenCalledTimes(1);
  });
});
