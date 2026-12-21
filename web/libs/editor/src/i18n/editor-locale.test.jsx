// @isolated-modules: MST freezes its tag union on first use, before other tests may register RichText.
import { expect, it, spyOn } from "bun:test";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { destroy, getEnv } from "mobx-state-tree";
import { getLocale, setLocale } from "@humansignal/core/lib/i18n";
import "../tags/visual/View";
import "../tags/object/RichText";
import "../tags/control/Labels/Labels.jsx";
import { EditingHistory } from "../components/BottomBar/HistoryActions";
import { configureStore } from "../configureStore";
import { Hotkey } from "../core/Hotkey";
import { EventInvoker } from "../utils/events";
import { useEditorMessages } from "../utils/messages";

function EditorHistory({ store }) {
  useEditorMessages(getEnv(store));
  return <EditingHistory entity={store.annotationStore.selected} />;
}

it("updates live editor messages and buttons without dropping draft, predictions, hotkeys or undo", async () => {
  const initial = getLocale();
  setLocale("zh-CN");
  const { store } = await configureStore(
    {
      config:
        '<View><Text name="txt" value="$text"/><Labels name="l" toName="txt"><Label value="Task"/></Labels></View>',
      task: {
        id: 1,
        data: { text: "Task" },
        annotations: [{ id: 2, result: [] }],
        predictions: [{ id: 3, result: [] }],
      },
      interfaces: ["basic"],
      messages: { NO_ACCESS: "Custom message" },
    },
    new EventInvoker(),
  );
  const messages = getEnv(store).messages;
  const setKeymap = spyOn(Hotkey, "setKeymap");
  const unbind = spyOn(Hotkey, "unbindAll");
  try {
    await waitFor(() => expect(store.hydrated).toBe(true));
    const annotation = store.annotationStore.selected;
    const prediction = store.annotationStore.predictions[0];
    const task = store.task;
    const keymap = Hotkey.keymap;
    annotation.deserializeResults([
      {
        id: "r1",
        type: "labels",
        from_name: "l",
        to_name: "txt",
        value: { start: 0, end: 4, text: "Task", labels: ["Task"] },
      },
    ]);
    const history = annotation.history;
    const undo = history.undoIdx;
    const draft = annotation.serializeAnnotation();
    expect(draft).toHaveLength(1);
    expect(history.canUndo).toBe(true);
    const { unmount } = render(<EditorHistory store={store} />);
    expect(messages.DONE).toBe("已完成！");
    const button = screen.getByRole("button", { name: "撤销" });
    for (const locale of ["en-US", "zh-CN"]) {
      act(() => setLocale(locale));
      expect(screen.getByRole("button", { name: locale === "zh-CN" ? "撤销" : "Undo" })).toBe(button);
      expect(window.Htx).toBe(store);
      expect(getEnv(store).messages).toBe(messages);
      expect(messages.DONE).toBe(locale === "zh-CN" ? "已完成！" : "Done!");
      expect(messages.NO_ACCESS).toBe("Custom message");
      expect(store.task).toBe(task);
      expect(store.annotationStore.selected).toBe(annotation);
      expect(store.annotationStore.predictions[0]).toBe(prediction);
      expect(annotation.serializeAnnotation()).toEqual(draft);
      expect(annotation.history).toBe(history);
      expect(history.undoIdx).toBe(undo);
      expect(Hotkey.keymap).toBe(keymap);
      expect(setKeymap).not.toHaveBeenCalled();
      expect(unbind).not.toHaveBeenCalled();
    }
    fireEvent.click(button);
    expect(annotation.serializeAnnotation()).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "重做" }));
    expect(annotation.serializeAnnotation()).toEqual(draft);
    unmount();
    setLocale("en-US");
    expect(messages.DONE).toBe("已完成！");
  } finally {
    setKeymap.mockRestore();
    unbind.mockRestore();
    destroy(store);
    Hotkey.unbindAll();
    setLocale(initial);
  }
});
