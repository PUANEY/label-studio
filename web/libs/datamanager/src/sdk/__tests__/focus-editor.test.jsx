import { expect, it, mock } from "bun:test";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { destroy } from "mobx-state-tree";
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

it("keeps the live editor through locale, prediction, retry and task changes", async () => {
  const oldSettings = window.APP_SETTINGS;
  window.APP_SETTINGS = { ...oldSettings, user: { id: 1 } };
  const first = { id: 11, data: { text: "one" }, annotations: [], drafts: [] };
  const second = { id: 22, data: { text: "two" }, annotations: [{ id: 19, result: [] }], drafts: [] };
  const taskStore = {
    list: [first, second],
    selected: first,
    setSelected(task) {
      this.selected = task;
    },
    applyTaskSnapshot: (data) => data,
    loadTaskHistory: async () => [],
  };
  let fail = true;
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
        return fail ? { error: true, $meta: { status: 500 } } : { id: 41, $meta: { status: 201 } };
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
    const source = wrapper.currentAnnotation;
    source.deserializeResults([
      {
        id: "r1",
        type: "labels",
        from_name: "l",
        to_name: "txt",
        value: { start: 0, end: 2, text: "on", labels: ["A"] },
      },
    ]);
    source.history.recordNow();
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
    fail = false;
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
  } finally {
    setLocale("zh-CN");
    window.APP_SETTINGS = oldSettings;
    destroy(editor);
  }
});
