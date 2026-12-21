import { afterEach, describe, expect, it } from "bun:test";
import { getLocale, setLocale } from "@humansignal/core/lib/i18n";
import { DEFAULT_HOTKEYS, HOTKEY_SECTIONS } from "./defaults";
import { localizeHotkey, localizeHotkeyUi, localizeSection } from "./i18n";

describe("hotkey-specific translations", () => {
  const originalLocale = getLocale();

  afterEach(() => setLocale(originalLocale));

  it("localizes every built-in section and action while preserving English defaults", () => {
    expect(HOTKEY_SECTIONS.filter((section) => localizeSection(section, "zh-CN").title === section.title)).toEqual([]);
    expect(
      DEFAULT_HOTKEYS.filter(
        (hotkey) =>
          localizeHotkey(hotkey, "zh-CN").label === hotkey.label ||
          localizeHotkey(hotkey, "zh-CN").description === hotkey.description,
      ),
    ).toEqual([]);
    expect(HOTKEY_SECTIONS.map((section) => localizeSection(section, "en-US"))).toEqual(HOTKEY_SECTIONS);
    expect(DEFAULT_HOTKEYS.map((hotkey) => localizeHotkey(hotkey, "en-US"))).toEqual(DEFAULT_HOTKEYS);
  });

  it("keeps custom descriptions and translates hotkey controls and dialogs", () => {
    expect(
      localizeHotkey(
        { element: "annotation:submit", label: "Submit Annotation", description: "Custom server description" },
        "zh-CN",
      ).description,
    ).toBe("Custom server description");
    expect(localizeHotkeyUi("duplicate_title", "zh-CN")).toBe("快捷键重复");
    expect(localizeHotkeyUi("duplicate_body", "zh-CN", { key: "Ctrl+Enter" })).toBe(
      "快捷键组合“Ctrl+Enter”已被以下操作使用：",
    );
    expect(localizeHotkeyUi("click_to_edit", "en-US")).toBe("Click to edit hotkey");
  });

  it("localizes annotation groups and actions with the active MZS locale", () => {
    setLocale("zh-CN");

    expect(
      localizeSection({
        id: "annotation",
        title: "Annotation Actions",
        description: "Shortcuts for common annotation tasks like submit, skip, undo and redo",
      }),
    ).toEqual({
      id: "annotation",
      title: "标注操作",
      description: "提交、跳过、撤销和重做等常用标注操作的快捷键",
    });
    expect(
      localizeHotkey({
        element: "annotation:submit",
        label: "Submit Annotation",
        description: "Submit the current annotation",
      }),
    ).toEqual({
      element: "annotation:submit",
      label: "提交标注",
      description: "提交当前标注",
    });

    setLocale("en-US");
    expect(
      localizeHotkey({
        element: "annotation:submit",
        label: "提交标注",
        description: "提交当前标注",
      }),
    ).toEqual({
      element: "annotation:submit",
      label: "Submit Annotation",
      description: "Submit the current annotation",
    });
  });
});
