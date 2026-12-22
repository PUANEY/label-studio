import { createElement } from "react";
import { renderHook } from "@testing-library/react";
import { MzsSlotsProvider, useMzsSlot, type MzsSlots } from "./index";

it("leaves a slot absent when no domain registers it", () => {
  expect(renderHook(() => useMzsSlot("projectSettings")).result.current).toBeUndefined();
});

it("exposes only the registered entry in the current provider", () => {
  const projectSettings: NonNullable<MzsSlots["projectSettings"]> = () => null;
  const { result } = renderHook(() => [useMzsSlot("projectSettings"), useMzsSlot("prelabelTrigger")], {
    wrapper: ({ children }) => createElement(MzsSlotsProvider, { slots: { projectSettings }, children }),
  });
  expect(result.current).toEqual([projectSettings, undefined]);
});
