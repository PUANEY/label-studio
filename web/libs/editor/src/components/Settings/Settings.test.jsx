import { afterEach, beforeEach, describe, expect, it, mock } from "bun:test";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { getLocale, setLocale } from "../../i18n";
import { Hotkey } from "../../core/Hotkey";
import Settings from "./Settings";

const createStore = () => ({
  showingSettings: true,
  toggleSettings: mock(),
  hasInterface: () => false,
  annotationStore: {
    names: {
      toJSON: () => ({}),
      get: () => undefined,
    },
  },
  settings: {
    annotationsListLayout: "horizontal",
  },
});

describe("classic editor hotkey settings", () => {
  const originalPath = window.location.pathname;
  const originalNamespaces = Hotkey.namespaces;

  let originalLocale;
  beforeEach(() => {
    originalLocale = getLocale();
    setLocale("en-US");
    // Other Bun files permanently mockModule Hotkey without namespaces().
    // HotkeysDescription calls it when the Hotkeys tab mounts — restore a stub so
    // this file stays order-independent (bun-testing: mockModule is process-global).
    if (typeof Hotkey.namespaces !== "function") {
      Hotkey.namespaces = () => ({});
    }
  });

  afterEach(() => {
    act(() => setLocale(originalLocale));
    Hotkey.namespaces = originalNamespaces;
    window.history.pushState({}, "", originalPath);
  });

  it("links to the current project's account hotkeys", async () => {
    window.history.pushState({}, "", "/projects/321/data");
    render(<Settings store={createStore()} />);

    fireEvent.click(screen.getByRole("tab", { name: "Hotkeys" }));

    expect(await screen.findByRole("link", { name: "Customize for this project" })).toHaveAttribute(
      "href",
      "/user/account/hotkeys?project=321",
    );
  });

  it("updates the open dialog and video tab without replacing the selected pane", () => {
    const store = createStore();
    store.annotationStore.names = { toJSON: () => ({ video: "video" }), get: () => ({ type: "video" }) };
    render(<Settings store={store} />);
    const general = screen.getByRole("tab", { name: "General" });
    expect(screen.getByRole("tab", { name: "Video" })).toBeInTheDocument();
    act(() => setLocale("zh-CN"));
    expect(screen.getByRole("tab", { name: "常规" })).toBe(general);
    expect(screen.getByRole("tab", { name: "视频" })).toBeInTheDocument();
    expect(screen.getByText("标注界面设置")).toBeInTheDocument();
    expect(screen.getByText("标注快捷键")).toBeInTheDocument();
    expect(screen.getByText("使用快捷键快速选择标签")).toBeInTheDocument();
  });

  it("pads tab content inside the edge-to-edge dialog body", () => {
    render(<Settings store={createStore()} />);

    expect(screen.getByTestId("editor-settings-modal")).toBeInTheDocument();
    const pane = screen.getByTestId("editor-settings-tab-pane-General");
    expect(pane.className).toContain("px-wide");
    expect(pane.className).toContain("pb-wide");
  });

  it("links to account hotkeys outside a project", async () => {
    window.history.pushState({}, "", "/user/account/hotkeys");
    render(<Settings store={createStore()} />);

    fireEvent.click(screen.getByRole("tab", { name: "Hotkeys" }));

    const link = await screen.findByRole("link", { name: "Customize hotkeys" });
    expect(link.getAttribute("href")).toBe("/user/account/hotkeys");
  });
});
