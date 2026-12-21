import { extendObservable, runInAction, when } from "mobx";
import { t } from "../i18n";
import { History } from "../utils/history";
import { predictionToLSF } from "./lsf-utils";

export function acknowledged(result) {
  const status = result?.$meta?.status ?? result?.status;
  return !result?.error && !result?.isCanceled && status >= 200 && status < 300;
}

// One gate per DM, including editor callbacks and browser Back. Only replace the
// destination while reading; once presentation begins it owns the editor exclusively.
export class FocusNavigation {
  generation = 0;
  committing = false;

  constructor(dm) {
    this.dm = dm;
    extendObservable(this, { prompt: null, busy: false, target: null }, {}, { deep: false });
  }

  get rows() {
    const { taskStore, dataStore } = this.dm.store;
    const store = dataStore ?? taskStore;
    return store.list.filter((row) => !store.itemsOutsidePages?.has(row.id));
  }

  neighbor(delta) {
    const current = this.target?.id ?? this.dm.store.taskStore.selected?.id;
    if (this.dm.isLabelStream) {
      if (window.APP_SETTINGS?.label_stream_navigation_disabled) return null;
      const history = this.dm.lsf?.lsf?.taskHistory ?? [];
      const index = history.findIndex((row) => row.taskId === current);
      if (index < 0 || index + delta < 0 || index + delta >= history.length) return null;
      const row = history[index + delta];
      return row && { id: row.taskId, annotation: row.annotationId, delta: (this.target?.delta ?? 0) + delta };
    }
    const rows = this.rows;
    const index = rows.findIndex((row) => (row.task_id ?? row.id) === current);
    if (index < 0) return null;
    const row = rows[index + delta];
    return row && { id: row.task_id ?? row.id, annotation: row.task_id ? row.id : undefined };
  }

  move(delta) {
    const target = this.neighbor(delta);
    if (target) return this.request(target);
  }

  leave() {
    return this.request({ exit: true });
  }

  choose(choice) {
    this.prompt?.(choice);
    runInAction(() => (this.prompt = null));
  }

  dispose() {
    this.generation++;
    this.choose("keep");
  }

  async request(target) {
    const dm = this.dm;
    const wrapper = dm.lsf;
    const editor = wrapper?.lsf;
    if (this.prompt || this.committing || editor?.isSubmitting || wrapper?.submitting) return;
    if (this.busy) {
      runInAction(() => (this.target = target));
      return;
    }
    if (editor?.isLoading && !editor.noTask) return;
    if (!target.exit && dm.mode !== "explorer" && !editor) return;
    if (editor?.commentStore?.hasUnsaved && !target.commentsConfirmed) {
      dm.store.showConfirm({
        title: t("dm.focus.comments"),
        onOk: () => this.request({ ...target, commentsConfirmed: true }),
        okText: t("settings.unsavedDiscard"),
      });
      return;
    }
    const generation = ++this.generation;
    runInAction(() => {
      this.busy = true;
      this.target = target;
    });
    const annotations = editor?.annotationStore?.annotations ?? [];
    const paused = [];
    let errorKey = "system.draftSaveFailed";
    try {
      editor?.setFlags({ isLoading: true });
      wrapper?.currentAnnotation?.syncPendingControlsForDraft?.();
      for (const annotation of annotations) {
        if (annotation.isReadOnly?.()) continue;
        if (annotation.autosave?.paused && annotation.history?.isFrozen) return;
        annotation.pauseAutosave();
        paused.push(annotation);
      }
      if (paused.some((a) => a.isDraftSaving)) {
        await when(() => paused.every((a) => !a.isDraftSaving), { timeout: 30000 });
      }
      if (generation !== this.generation) return;
      const dirty = paused.filter((a) => a.needsDraftSave());
      const versions = paused.map((a) => a.history?.history?.[a.history.undoIdx]);
      if (dirty.length) {
        const choice = await new Promise((resolve) => runInAction(() => (this.prompt = resolve)));
        if (choice === "keep" || generation !== this.generation) return;
        if (choice === "save") {
          for (const annotation of dirty) {
            const id = annotation.draftId;
            const result = await annotation.saveDraftImmediatelyWithResults();
            if (generation !== this.generation) return;
            if (!acknowledged(result) || !(id || result.id > 0)) throw new Error("Unconfirmed draft");
          }
        }
      }
      errorKey = "dm.focus.loadFailed";
      while (generation === this.generation) {
        const next = this.target;
        let data;
        try {
          if (!next.exit) data = await this.fetchTask(next.id);
        } catch (error) {
          if (next !== this.target) continue;
          throw error;
        }
        if (generation !== this.generation) return;
        if (next !== this.target) continue;
        if (paused.some((a, i) => a.history?.history?.[a.history.undoIdx] !== versions[i])) return;
        this.committing = true;
        if (next.exit) {
          await dm.store.closeLabeling({ focusApproved: true });
        } else {
          await this.present(data, next);
        }
        paused.length = 0;
        return true;
      }
    } catch {
      if (generation === this.generation) dm.invoke("toast", { type: "error", message: t(errorKey) });
    } finally {
      if (generation === this.generation && dm.lsf === wrapper) {
        editor?.setFlags({ isLoading: false });
        for (const annotation of paused) annotation.startAutosave();
      }
      this.committing = false;
      runInAction(() => {
        this.busy = false;
        this.target = null;
      });
    }
  }

  async fetchTask(taskID) {
    // Request complete annotations here: a second lazy GET after reset would
    // make a destination failure destructive. Never prefetch adjacent tasks.
    const params = { taskID, annotations_ordering: "-id" };
    if (this.dm.isLabelStream) params.interaction = "labelstream";
    const data = await this.dm.apiCall("task", params);
    if (
      !data?.data ||
      data.id !== taskID ||
      data.error ||
      data.isCanceled ||
      data.$meta?.status >= 400 ||
      data.annotations?.some((a) => a.is_stub)
    ) {
      throw new Error("Task unavailable");
    }
    return { annotations: [], predictions: [], drafts: [], ...data };
  }

  async present(data, next) {
    const dm = this.dm;
    const tasks = dm.store.taskStore;
    const task = tasks.applyTaskSnapshot(data);
    if (dm.lsf) {
      const annotation = next.annotation ?? (dm.isLabelStream ? task.annotations[0]?.id : "auto");
      await dm.lsf.selectTask(task, annotation, true);
      if (next.delta) dm.lsf.lsf.incrementQueuePosition(next.delta);
    } else {
      this.initial = next;
      dm.setMode("labeling");
    }
    tasks.setSelected(task);
    this.updateUrl(task.id, next.annotation, next.replace ?? !!dm.lsf);
  }

  updateUrl(task, annotation, replace = true) {
    const params = this.dm.isLabelStream ? { labeling: 1 } : { task, annotation, region: null, interaction: null };
    History.navigate(params, replace);
  }

  async refreshPredictions() {
    const wrapper = this.dm.lsf;
    const taskId = wrapper?.task?.id;
    if (!taskId || !wrapper.lsf || this.busy) return;
    const generation = this.generation;
    const response = await this.dm.apiCall("taskPredictions", { task: taskId });
    if (generation !== this.generation || wrapper !== this.dm.lsf || response?.error) return;
    this.addPredictions(taskId, response?.results ?? response ?? []);
  }

  // Add only new predictions, never select them or reinitialize the annotation store.
  addPredictions(taskId, predictions) {
    const wrapper = this.dm.lsf;
    if (!wrapper || wrapper.task?.id !== taskId || this.busy || !Array.isArray(predictions)) return;
    const store = wrapper.lsf.annotationStore;
    for (const prediction of predictions) {
      if (!Array.isArray(prediction.result) || (prediction.task && prediction.task !== taskId)) continue;
      if (store.predictions.some((p) => p.pk === String(prediction.id))) continue;
      const model = store.addPrediction(predictionToLSF(prediction));
      model.deserializeResults(
        prediction.result.map((r) => ({ ...r, origin: "prediction" })),
        { hidden: true },
      );
    }
  }
}
