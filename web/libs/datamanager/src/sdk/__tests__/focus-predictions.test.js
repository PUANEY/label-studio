import { describe, expect, it, mock } from "bun:test";
import { refreshPredictions } from "../focus-predictions";

const setup = () => {
  const store = {
    reconcilePredictions: mock(),
  };
  const wrapper = { task: { id: 11 }, lsf: { annotationStore: store } };
  const focus = {
    dm: { lsf: wrapper, apiCall: mock(async () => ({ results: [] })) },
    generation: 3,
    taskGeneration: 2,
    busy: false,
  };
  return { focus, wrapper, store };
};

describe("refreshPredictions", () => {
  it("replaces the focused task predictions with the authoritative response", async () => {
    const { focus, store } = setup();
    focus.dm.apiCall.mockResolvedValueOnce({
      results: [
        { id: 9, task: 11, result: [{ id: "r1" }], model_version: "v1" },
        { id: 8, task: 11, result: [] },
      ],
    });

    await refreshPredictions(focus);

    expect(focus.dm.apiCall).toHaveBeenCalledWith("taskPredictions", { task: 11 });
    expect(store.reconcilePredictions).toHaveBeenCalledWith([
      expect.objectContaining({ pk: "9", task: 11, model_version: "v1", result: [{ id: "r1" }] }),
      expect.objectContaining({ pk: "8", task: 11, result: [] }),
    ]);
  });

  it("does not apply a response after the focused task generation changes", async () => {
    const { focus, store } = setup();
    let resolve;
    focus.dm.apiCall.mockReturnValueOnce(new Promise((res) => (resolve = res)));
    const pending = refreshPredictions(focus);

    focus.generation++;
    resolve({ results: [{ id: 9, task: 11, result: [] }] });
    await pending;

    expect(store.reconcilePredictions).not.toHaveBeenCalled();
  });

  it("does not refresh while focus navigation is busy", async () => {
    const { focus, store } = setup();
    focus.busy = true;

    await refreshPredictions(focus);

    expect(focus.dm.apiCall).not.toHaveBeenCalled();
    expect(store.reconcilePredictions).not.toHaveBeenCalled();
  });

  it("lets the last concurrent refresh win", async () => {
    const { focus, store } = setup();
    const first = Promise.withResolvers();
    const second = Promise.withResolvers();
    focus.dm.apiCall.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);

    const older = refreshPredictions(focus);
    const newer = refreshPredictions(focus);
    second.resolve({ results: [{ id: 2, task: 11, result: [] }] });
    await newer;
    first.resolve({ results: [{ id: 1, task: 11, result: [] }] });
    await older;

    expect(store.reconcilePredictions).toHaveBeenCalledTimes(1);
    expect(store.reconcilePredictions.mock.calls[0][0][0].pk).toBe("2");
  });

  it("does not clear predictions for null or unsuccessful responses", async () => {
    const { focus, store } = setup();
    focus.dm.apiCall.mockResolvedValueOnce(null).mockResolvedValueOnce({ $meta: { status: 503 } });

    await refreshPredictions(focus);
    await refreshPredictions(focus);

    expect(store.reconcilePredictions).not.toHaveBeenCalled();
  });
});
