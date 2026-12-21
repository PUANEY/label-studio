import { extendObservable, runInAction, when } from "mobx";
import { isAlive, isStateTreeNode } from "mobx-state-tree";
import { t } from "../i18n";
import { History } from "../utils/history";
import { refreshPredictions } from "./focus-predictions";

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
    extendObservable(this, { prompt: null, busy: false, target: null, taskGeneration: 0 }, {}, { deep: false });
  }

  get task() {
    return this.dm.store?.taskStore?.selected;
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
    this.initial?.reject(new Error("Editor disposed"));
    this.choose("keep");
  }

  async request(target, { submitted, startup = false } = {}) {
    const dm = this.dm;
    const wrapper = dm.lsf;
    const editor = wrapper?.lsf;
    if (this.prompt || this.committing || (!submitted && (editor?.isSubmitting || wrapper?.submitting))) return false;
    if (this.busy) {
      runInAction(() => (this.target = target));
      return;
    }
    if (editor?.isLoading && !editor.noTask && !startup && !submitted) return false;
    if (!target.exit && dm.mode !== "explorer" && !editor) return;
    if (editor?.commentStore?.hasUnsaved && !target.commentsConfirmed) {
      const generation = this.generation;
      dm.store.showConfirm({
        title: t("dm.focus.comments"),
        onOk: () => {
          if (this.generation === generation && dm.lsf === wrapper) {
            return this.request({ ...target, commentsConfirmed: true }, { submitted, startup });
          }
        },
        okText: t("settings.unsavedDiscard"),
      });
      return;
    }
    const generation = ++this.generation;
    const current = () => generation === this.generation && dm.lsf === wrapper && wrapper?.lsf === editor;
    runInAction(() => {
      this.busy = true;
      this.target = target;
    });
    const annotations = editor?.annotationStore?.annotations ?? [];
    const paused = [];
    let errorKey = "system.draftSaveFailed";
    try {
      editor?.setFlags({ isLoading: true });
      if (!submitted) wrapper?.currentAnnotation?.syncPendingControlsForDraft?.();
      for (const annotation of annotations) {
        if (annotation === submitted || annotation.isReadOnly?.()) continue;
        if (annotation.autosave?.paused && annotation.history?.isFrozen) return;
        annotation.pauseAutosave();
        paused.push(annotation);
      }
      if (paused.some((a) => a.isDraftSaving)) {
        await when(() => paused.every((a) => !a.isDraftSaving), { timeout: 30000 });
      }
      if (!current()) return false;
      const dirty = paused.filter((a) => a.needsDraftSave());
      const versions = paused.map((a) => a.history?.history?.[a.history.undoIdx]);
      if (dirty.length) {
        const choice = await new Promise((resolve) => runInAction(() => (this.prompt = resolve)));
        if (choice === "keep" || !current()) return false;
        if (choice === "save") {
          for (const annotation of dirty) {
            const id = annotation.draftId;
            const result = await annotation.saveDraftImmediatelyWithResults();
            if (!current()) return false;
            if (!acknowledged(result) || !(id || result.id > 0)) throw new Error("Unconfirmed draft");
          }
        }
      }
      errorKey = "dm.focus.loadFailed";
      while (current()) {
        const next = this.target;
        let data;
        try {
          if (!next.exit) data = await this.fetchTask(next);
        } catch (error) {
          if (next !== this.target) continue;
          throw error;
        }
        if (!current()) return false;
        if (next !== this.target) continue;
        if (paused.some((a, i) => a.history?.history?.[a.history.undoIdx] !== versions[i])) return false;
        this.committing = true;
        if (next.exit) {
          await dm.store.closeLabeling({ focusApproved: true });
        } else if (next.queue && !data) {
          editor.setFlags({ noTask: true });
          dm.invoke("labelStreamFinished");
          return false;
        } else {
          await this.present(data, next, current);
        }
        paused.length = 0;
        return true;
      }
    } catch {
      if (generation === this.generation && (!wrapper || current()))
        dm.invoke("toast", { type: "error", message: t(errorKey) });
      return false;
    } finally {
      if (generation === this.generation && dm.lsf === wrapper) {
        editor?.setFlags({ isLoading: false });
        for (const annotation of paused) {
          if (isStateTreeNode(annotation) && !isAlive(annotation)) continue;
          if (annotation.resumeAutosaveAfterNavigation) annotation.resumeAutosaveAfterNavigation();
          else annotation.startAutosave();
        }
      }
      this.committing = false;
      runInAction(() => {
        this.busy = false;
        this.target = null;
      });
    }
  }

  async fetchTask({ id: taskID, queue, comment }) {
    // Request complete annotations here: a second lazy GET after reset would
    // make a destination failure destructive. Never prefetch adjacent tasks.
    const params = { taskID, annotations_ordering: "-id" };
    if (comment) params.with_comment = comment;
    if (this.dm.isLabelStream) params.interaction = "labelstream";
    const data = queue
      ? await this.dm.store.taskStore.loadNextTask({ select: false, stage: true })
      : await this.dm.apiCall("task", params);
    const status = data?.$meta?.status ?? data?.status;
    if (queue && status === 404) return null;
    if (
      !data?.data ||
      !data.id ||
      (!queue && data.id !== taskID) ||
      data.error ||
      data.isCanceled ||
      status >= 400 ||
      data.annotations?.some((a) => a.is_stub || !Array.isArray(a.result)) ||
      data.predictions?.some((p) => !Array.isArray(p.result)) ||
      data.drafts?.some((d) => !Array.isArray(d.result))
    ) {
      throw new Error("Task unavailable");
    }
    return { annotations: [], predictions: [], drafts: [], ...data };
  }

  async present(data, next, current) {
    const dm = this.dm;
    const tasks = dm.store.taskStore;
    const wrapper = dm.lsf;
    const generation = this.generation;
    const commit = (owner) => {
      if (this.generation !== generation || owner !== dm.lsf) throw new Error("Stale task");
      const assignedFinished = next.queue && tasks.selected?.assigned_task && data.assigned_task === false;
      const task = tasks.applyTaskSnapshot(data);
      if (!task) throw new Error("Missing task");
      const route = { ...next, id: task.id };
      this.updateUrl(route, next.replace ?? !!wrapper);
      this.route = route;
      owner.task = task;
      owner.lsf.setFlags({ noTask: false });
      if (next.queue) owner.lsf.moveTaskToHistoryEnd?.(task.id);
      if (next.delta) owner.lsf.incrementQueuePosition(next.delta);
      runInAction(() => this.taskGeneration++);
      tasks.setSelected(task);
      if (assignedFinished) dm.invoke("assignedStreamFinished");
    };
    if (wrapper) {
      if (!current()) return;
      wrapper.presentFocusTask(data, next, commit);
      return;
    }
    // Mount the first editor with pending data, not a published DM selection.
    let timeout;
    try {
      await new Promise((resolve, reject) => {
        this.initial = { data, next, commit, resolve, reject };
        timeout = setTimeout(() => reject(new Error("Editor initialization timed out")), 30000);
        dm.setMode("labeling");
      });
    } catch (error) {
      if (generation === this.generation) dm.setMode("explorer");
      throw error;
    } finally {
      clearTimeout(timeout);
      this.initial = null;
    }
  }

  updateUrl({ id: task, annotation, region, viewAll }, replace = true) {
    const params = this.dm.isLabelStream
      ? { labeling: 1, task: null, annotation: null, region: null, viewAll: null }
      : {
          task,
          annotation: annotation === "auto" ? null : annotation,
          region,
          viewAll: viewAll ? 1 : null,
          interaction: null,
          labeling: null,
        };
    History.navigate(params, replace);
  }

  refreshPredictions() {
    return refreshPredictions(this);
  }
}
