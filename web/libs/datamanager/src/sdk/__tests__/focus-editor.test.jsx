import { expect, it, mock } from "bun:test";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { destroy, isAlive } from "mobx-state-tree";
import "../../../../editor/src/tags/visual/View";
import "../../../../editor/src/tags/object/RichText";
import "../../../../editor/src/tags/control/Labels/Labels.jsx";
import Editor from "../../../../editor/src/stores/AppStore";
import { EventInvoker } from "../../../../editor/src/utils/events";
import { FocusBar } from "../../components/Label/FocusBar";
import { setLocale } from "../../i18n";
import { FocusNavigation } from "../focus-navigation";
import { LSFWrapper } from "../lsf-sdk";

class TestWrapper extends LSFWrapper {
  initLabelStudio(settings) {
    this.settings = settings;
  }
}

async function withEditor(check) {
  const oldSettings = window.APP_SETTINGS;
  const oldUrl = window.location.href;
  window.history.replaceState(null, "", "?tab=7&task=11");
  window.APP_SETTINGS = { ...oldSettings, user: { id: 1 } };
  const first = {
    id: 11,
    data: { text: "one" },
    annotations: [],
    drafts: [],
    deleteDraft: mock(),
    deleteAnnotation: mock(),
  };
  const second = {
    id: 22,
    data: { text: "two" },
    annotations: [{ id: 19, result: [] }],
    drafts: [],
    deleteDraft: mock(),
  };
  const taskStore = {
    list: [first, second],
    selected: first,
    setSelected(task) {
      this.selected = task;
    },
    applyTaskSnapshot: (data) => data,
    loadTask: mock(async (id) => {
      taskStore.selected = taskStore.list.find((row) => row.id === id);
      return taskStore.selected;
    }),
    loadTaskHistory: async () => [],
  };
  const draft = { fail: true };
  const dm = {
    store: {
      taskStore,
      users: [],
      project: { id: 1 },
      labelingConfig:
        '<View><Text name="txt" value="$text"/><Labels name="l" toName="txt"><Label value="A"/></Labels></View>',
    },
    invoke: mock(),
    hasInterface: () => false,
    apiCall: mock(async (method) => {
      if (method === "task") return second;
      if (method === "createDraftForTask")
        return draft.fail ? { error: true, $meta: { status: 500 } } : { id: 41, $meta: { status: 201 } };
      return {};
    }),
  };
  dm.store.SDK = dm;
  dm.focus = new FocusNavigation(dm);
  const wrapper = (dm.lsf = new TestWrapper(dm, null, { task: first }));
  const events = new EventInvoker();
  for (const name of ["labelStudioLoad", "storageInitialized", "submitDraft"]) {
    events.on(name, wrapper.settings[`on${name[0].toUpperCase()}${name.slice(1)}`]);
  }
  const editor = Editor.create(
    {
      config: wrapper.settings.config,
      task: { id: 11, data: JSON.stringify(first.data) },
      interfaces: wrapper.settings.interfaces,
    },
    { events, settings: {}, messages: {} },
  );
  try {
    editor.initializeStore({});
    await waitFor(() => expect(editor.hydrated).toBe(true));
    await check({ dm, editor, wrapper, first, second, taskStore, draft, events });
  } finally {
    wrapper.destroy();
    destroy(editor);
    setLocale("zh-CN");
    window.APP_SETTINGS = oldSettings;
    window.history.replaceState(null, "", oldUrl);
  }
}

const label = (text) => ({
  id: "r1",
  type: "labels",
  from_name: "l",
  to_name: "txt",
  value: { start: 0, end: 2, text, labels: ["A"] },
});

function edit(annotation, text) {
  annotation.deserializeResults([label(text)]);
  annotation.history.recordNow();
  expect(annotation.needsDraftSave()).toBe(true);
}

it("a late draft DELETE updates only A after switching to and editing B", () =>
  withEditor(async ({ dm, editor, wrapper, first, second, taskStore, events }) => {
    const deletion = Promise.withResolvers();
    dm.apiCall.mockReturnValueOnce(deletion.promise);
    const source = wrapper.currentAnnotation;
    source.setDraftId(41);
    let pending;
    events.on("deleteAnnotation", (...args) => {
      pending = wrapper.settings.onDeleteAnnotation(...args);
      return pending;
    });
    editor.annotationStore.deleteAnnotation(source);
    expect(isAlive(source)).toBe(false);
    expect(dm.apiCall).toHaveBeenCalledWith("deleteDraft", { draftID: 41 });
    await dm.focus.request({ id: 22 });
    const current = wrapper.currentAnnotation;
    edit(current, "tw");
    const undo = current.history.undoIdx;
    deletion.resolve({ $meta: { status: 204 } });
    await pending;
    expect(first.deleteDraft).toHaveBeenCalledWith(41);
    expect(second.deleteDraft).not.toHaveBeenCalled();
    expect(taskStore.loadTask).not.toHaveBeenCalled();
    expect(wrapper.currentAnnotation).toBe(current);
    expect(current.history.undoIdx).toBe(undo);
    expect(current.needsDraftSave()).toBe(true);
    expect(taskStore.selected.id).toBe(22);
    expect(editor.task.id).toBe(22);
    expect(window.location.search).toContain("task=22");
  }));

for (const entry of ["loadTask", "request"]) {
  it(`${entry} rolls back a failed editor initialization without losing live edits`, () =>
    withEditor(async ({ dm, editor, wrapper, first, taskStore }) => {
      const source = wrapper.currentAnnotation;
      edit(source, "on");
      const undo = source.history.undoIdx;
      const initialize = editor.initializeStore;
      let during;
      editor.initializeStore = (data) => {
        initialize(data);
        during = [wrapper.task.id, taskStore.selected.id];
        throw new Error("failed after deserialization");
      };
      const pending = entry === "request" ? dm.focus.request({ id: 22 }) : wrapper.loadTask(22);
      expect(dm.focus.prompt).toBeTruthy();
      dm.focus.choose("discard");
      await pending;
      expect(during).toEqual([11, 11]);
      expect(editor.task.id).toBe(11);
      expect(editor.taskHistory.some((item) => item.taskId === 22)).toBe(false);
      expect(taskStore.selected).toBe(first);
      expect(wrapper.task).toBe(first);
      expect(wrapper.currentAnnotation).toBe(source);
      expect(source.history.undoIdx).toBe(undo);
      expect(source.serializeAnnotation()).toHaveLength(1);
      expect(editor.hydrated).toBe(true);
      expect(editor.isLoading).toBe(false);
      expect(window.location.search).toBe("?tab=7&task=11");
      editor.initializeStore = initialize;
      const retry = wrapper.loadTask(22);
      dm.focus.choose("discard");
      await retry;
      expect(editor.task.id).toBe(22);
      expect(wrapper.currentAnnotation.pk).toBe("19");
    }));
}

it("stages next_task after submit and moves history only on success", () =>
  withEditor(async ({ dm, wrapper, editor, second, taskStore }) => {
    dm.isLabelStream = true;
    wrapper.labelStream = true;
    const source = wrapper.currentAnnotation;
    const response = Promise.withResolvers();
    taskStore.loadNextTask = mock(() => response.promise);
    wrapper.submitting = true;
    const pending = wrapper.loadTask(undefined, undefined, false, { submitted: source });
    expect(editor.task.id).toBe(11);
    expect(taskStore.selected.id).toBe(11);
    expect(editor.taskHistory.some((item) => item.taskId === 22)).toBe(false);
    response.resolve(second);
    expect(await pending).toBe(true);
    expect(editor.task.id).toBe(22);
    expect(wrapper.task.id).toBe(22);
    expect(taskStore.selected.id).toBe(22);
    expect(editor.taskHistory.at(-1).taskId).toBe(22);
    expect(window.location.search).toContain("labeling=1");
    expect(window.location.search).not.toContain("task=11");
  }));

it("keeps the source even if committing the destination URL fails", () =>
  withEditor(async ({ dm, wrapper, editor, first, taskStore }) => {
    const source = wrapper.currentAnnotation;
    dm.focus.updateUrl = () => {
      throw new Error("history unavailable");
    };
    expect(await wrapper.loadTask(22)).toBe(false);
    expect(wrapper.task).toBe(first);
    expect(taskStore.selected).toBe(first);
    expect(editor.task.id).toBe(11);
    expect(wrapper.currentAnnotation).toBe(source);
    expect(dm.focus.taskGeneration).toBe(0);
  }));

it("selects the linked prediction and region on the reused editor", () =>
  withEditor(async ({ dm, wrapper, editor, second }) => {
    second.predictions = [{ id: 35, result: [label("tw")] }];
    await dm.focus.request({ id: 22, annotation: "35", region: "r1", viewAll: true });
    expect(wrapper.currentAnnotation.pk).toBe("35");
    expect(wrapper.currentAnnotation.type).toBe("prediction");
    expect(wrapper.currentAnnotation.regionStore.selection.size).toBe(1);
    expect(editor.annotationStore.viewingAll).toBe(true);
    expect(window.location.search).toContain("region=r1");
    const selected = wrapper.currentAnnotation;
    dm.apiCall.mockResolvedValueOnce(second.predictions);
    await dm.focus.refreshPredictions();
    expect(wrapper.currentAnnotation).toBe(selected);
    expect(selected.regionStore.selection.size).toBe(1);
    dm.apiCall.mockResolvedValueOnce([{ id: 35, result: [] }]);
    await dm.focus.refreshPredictions();
    expect(wrapper.currentAnnotation.pk).toBe("35");
    expect(wrapper.currentAnnotation.regionStore.regions).toHaveLength(0);
    editor.annotationStore.toggleViewingAllAnnotations();
  }));

it("localizes all draft confirmation actions when the DM locale changes", () =>
  withEditor(async ({ dm, wrapper }) => {
    edit(wrapper.currentAnnotation, "on");
    setLocale("zh-CN");
    const view = render(<FocusBar store={dm.store} />);
    let pending;
    try {
      act(() => {
        pending = dm.focus.request({ id: 22 });
      });
      for (const name of ["保存并继续", "放弃修改", "继续编辑"]) {
        expect(await screen.findByRole("button", { name })).toBeInTheDocument();
      }
      act(() => setLocale("en-US"));
      for (const name of ["Save and continue", "Discard changes", "Keep editing"]) {
        expect(screen.getByRole("button", { name })).toBeInTheDocument();
      }
      await userEvent.click(screen.getByRole("button", { name: "Keep editing" }));
      expect(await pending).toBe(false);
    } finally {
      if (dm.focus.prompt) act(() => dm.focus.choose("keep"));
      view.unmount();
    }
  }));

it("keeps the live editor through locale, prediction, retry and task changes", () =>
  withEditor(async ({ dm, wrapper, editor, draft }) => {
    const source = wrapper.currentAnnotation;
    edit(source, "on");
    const undo = source.history.undoIdx;
    expect(source.needsDraftSave()).toBe(true);
    setLocale("zh-CN");
    render(<FocusBar store={dm.store} />);
    act(() => setLocale("en-US"));
    dm.apiCall.mockResolvedValueOnce([
      { id: 18, task: 11, result: [] },
      { id: 17, task: 22, result: [] },
    ]);
    await dm.focus.refreshPredictions();
    expect(wrapper.currentAnnotation).toBe(source);
    expect(wrapper.predictions).toHaveLength(1);
    expect(source.history.undoIdx).toBe(undo);
    dm.apiCall.mockResolvedValueOnce([{ id: 21, task: 11, result: [label("on")] }]);
    await dm.focus.refreshPredictions();
    expect(wrapper.predictions.map((model) => model.pk)).toEqual(["21"]);
    expect(wrapper.currentAnnotation).toBe(source);
    expect(source.history.undoIdx).toBe(undo);
    expect(source.needsDraftSave()).toBe(true);
    source.submissionInProgress();
    source.sendUserGenerate();
    dm.apiCall.mockRejectedValueOnce(new Error("offline"));
    expect(await wrapper.settings.onSubmitAnnotation(editor, source)).toBe(false);
    expect(source.submissionStarted).toBe(0);
    expect(source.needsDraftSave()).toBe(true);
    expect(editor.isLoading).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(dm.focus.prompt).toBeTruthy());
    act(() => dm.focus.choose("save"));
    await waitFor(() => expect(dm.focus.busy).toBe(false));
    expect(source.needsDraftSave()).toBe(true);
    expect(source.history.undoIdx).toBe(undo);
    expect(source.serializeAnnotation()).toHaveLength(1);
    draft.fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(dm.focus.prompt).toBeTruthy());
    act(() => dm.focus.choose("save"));
    await waitFor(() => expect(editor.task.id).toBe(22));
    expect(wrapper.lsf).toBe(editor);
    expect(wrapper.currentAnnotation.pk).toBe("19");
    expect(wrapper.currentAnnotation.history.canUndo).toBe(false);
    expect(wrapper.currentAnnotation.draftId).toBe(0);
    expect(wrapper.currentAnnotation.serializeAnnotation()).toEqual([]);
    expect(wrapper.predictions).toHaveLength(0);
  }));
