import { predictionToLSF } from "./lsf-utils";

const refreshSequences = new WeakMap();

/**
 * Reload the predictions for the currently focused task without touching the
 * annotation selection, draft, or undo history.
 */
export async function refreshPredictions(focus) {
  const wrapper = focus?.dm?.lsf;
  const taskId = wrapper?.task?.id;
  if (!taskId || !wrapper?.lsf || focus.busy) return;

  const sequence = (refreshSequences.get(focus) ?? 0) + 1;
  refreshSequences.set(focus, sequence);
  const generation = focus.generation;
  const taskGeneration = focus.taskGeneration;
  const response = await focus.dm.apiCall("taskPredictions", { task: taskId });

  if (
    sequence !== refreshSequences.get(focus) ||
    generation !== focus.generation ||
    taskGeneration !== focus.taskGeneration ||
    focus.busy ||
    wrapper !== focus.dm.lsf ||
    wrapper.task?.id !== taskId ||
    response?.error ||
    response?.isCanceled
  ) {
    return;
  }

  const status = response?.$meta?.status ?? response?.status;
  if (status != null && (status < 200 || status >= 300)) return;
  if (response == null) return;
  const predictions = response?.results ?? response;
  if (!Array.isArray(predictions)) return;

  const valid = predictions.filter(
    (prediction) =>
      Array.isArray(prediction?.result) && (!prediction.task || String(prediction.task) === String(taskId)),
  );
  wrapper.lsf.annotationStore.reconcilePredictions(valid.map(predictionToLSF));
}
