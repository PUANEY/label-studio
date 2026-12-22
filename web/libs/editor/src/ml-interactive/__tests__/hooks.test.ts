import { afterEach, describe, expect, it, spyOn } from "bun:test";
import { renderHook } from "@testing-library/react";
import { useInteractiveCapabilities } from "../hooks";
import { interactiveCapabilityStore } from "../store";

const makeEditorStore = (disabled: boolean) => ({
  project: { id: 7 },
  task: { id: 99 },
  hasInterface: (name: string) => disabled && name === "ml-interactive:disabled",
});

afterEach(() => interactiveCapabilityStore.invalidateAll());

describe("task editor ML discovery", () => {
  it("skips discovery for restricted editor sessions", () => {
    const load = spyOn(interactiveCapabilityStore, "load").mockResolvedValue(undefined);
    try {
      renderHook(() => useInteractiveCapabilities(7, 99, makeEditorStore(true)));
      expect(load).not.toHaveBeenCalled();
    } finally {
      load.mockRestore();
    }
  });

  it("discovers available capabilities in authorized editor sessions", () => {
    const load = spyOn(interactiveCapabilityStore, "load").mockResolvedValue(undefined);
    try {
      renderHook(() => useInteractiveCapabilities(7, 99, makeEditorStore(false)));
      expect(load).toHaveBeenCalledWith(7, 99);
    } finally {
      load.mockRestore();
    }
  });
});
