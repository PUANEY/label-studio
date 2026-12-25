/**
 * 数据管理上方的定开工具条（对照截图 14）：状态快捷筛选、开始标注、智能标注入口与任务统计。
 *
 * 只在应用层追加，不改 DM/编辑器装载链路：
 * - 快捷筛选通过当前视图的过滤器 API 表达「未标注 / 已标注」（completed_at 不存在 / 存在），
 *   口径与后端 is_labeled 一致（completed_at 在任务完成全部必需标注时写入）。
 * - 开始标注复用 DM 既有的 startLabelStream；智能标注打开预标注触发弹窗。
 */

import { useEffect, useLayoutEffect, useMemo, useReducer, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { observer } from "mobx-react";
import { ToastType, useToast } from "@humansignal/ui";
import { Button, Dropdown, Tag } from "antd5";
import { CaretDownIcon, PackageIcon, PlayIcon, SparkleIcon } from "@phosphor-icons/react";
import { useJob, usePermissions, usePrelabelPolicy } from "../../api/hooks";
import { mzsRequest } from "../../api";
import type { Job } from "../../types";
import { useI18n } from "../../i18n";
import { PrelabelTriggerModal } from "./PrelabelTriggerModal";
import "./DmBar.css";

/**
 * 快捷筛选使用的列：任务完成时间（写入即已标注，口径与后端 is_labeled 一致）。
 * DM 前端的「为空」操作符是 empty + 布尔值：true = 未标注，false = 已标注。
 */
const DM_ACTION_ICON_SIZE = 16;
const QUICK_FILTER_ID = "filter:tasks:completed_at";

type QuickFilter = "all" | "unlabeled" | "labeled";

interface DmView {
  id: string | number;
  /** 视图筛选的连接方式：and / or。 */
  conjunction?: string;
  filters: Array<{
    filter?: { id?: string };
    operator?: string;
    value?: unknown;
    setFilter: (type: unknown, save?: boolean) => void;
    setOperator: (operator: string) => void;
    setValue: (value: unknown) => void;
    delete: () => void;
  }>;
  availableFilters: Array<{ id: string }>;
  createFilter: () => void;
  save: (options?: { reload?: boolean; interaction?: string }) => unknown;
  target?: string;
  isLockedByManager?: boolean;
  selected?: { snapshot?: { all?: boolean; included?: (number | string)[] } };
}

/** DM store 里的项目与任务计数（原生 DM 接口返回的精简字段）。 */
interface DmProject {
  task_count?: number;
  queue_total?: number;
  finished_task_number?: number;
  annotation_count?: number;
}

interface DmTaskStore {
  total?: number;
  totalAnnotations?: number;
  totalPredictions?: number;
}

interface DmStore {
  mode?: string;
  currentView?: DmView;
  taskStore?: DmTaskStore;
  project?: DmProject;
  startLabelStream?: (options?: { pushState?: boolean }) => void;
}

export interface DmInstance {
  focus?: {
    refreshPredictions: () => Promise<void>;
    busy?: boolean;
    generation?: number;
    taskGeneration?: number;
    task?: { id?: string | number; updated_at?: string };
  };
  store?: DmStore;
  on?: (event: string, handler: () => void) => void;
  off?: (event: string, handler: () => void) => void;
}

interface MzsDmBarProps {
  dm: DmInstance;
  projectId: number;
  projectTitle: string;
  onCreateDelivery?: (taskIds: number[]) => void;
}

const getExplicitSelection = (view?: DmView) => {
  const snapshot = view?.selected?.snapshot;
  const ids = snapshot && !snapshot.all ? snapshot.included?.map(Number) : undefined;
  return ids?.every((id) => Number.isSafeInteger(id) && id > 0) ? ids : undefined;
};

const canDeliverSelection = (ids?: number[]): ids is number[] => !!ids?.length && ids.length <= 10_000;

export const MzsDmBar = observer(({ dm, projectId, projectTitle, onCreateDelivery }: MzsDmBarProps) => {
  const { t, isZh } = useI18n();
  const toast = useToast();
  const { has, isError } = usePermissions();
  const canCreateDelivery = !isError && has("projects.view") && has("deliveries.create");
  const canRunPrelabel = has("prelabel.run");
  const [prelabelOpen, setPrelabelOpen] = useState(false);
  const focus = dm.focus;
  const taskId = focus?.task?.id;
  const taskGeneration = focus?.taskGeneration;
  const navigationGeneration = focus?.generation;
  const mode = dm.store?.mode ?? "explorer";
  const context = `${projectId}:${taskId}:${taskGeneration}`;
  const editorTaskId = taskId == null ? undefined : Number(taskId);
  const showEditorEntry = canRunPrelabel && mode !== "explorer" && Number.isSafeInteger(editorTaskId);
  const anchor = useRef<HTMLSpanElement>(null);
  const [focusBar, setFocusBar] = useState<HTMLElement | null>(null);
  const editorSession = useMemo(
    () =>
      showEditorEntry && !focus?.busy
        ? { dm, focus, taskId, taskGeneration, navigationGeneration, mode, context }
        : undefined,
    [showEditorEntry, dm, focus, focus?.busy, taskId, taskGeneration, navigationGeneration, mode, context],
  );
  const currentEditor = useRef(editorSession);
  const [editorDialog, setEditorDialog] = useState<typeof editorSession>();

  useLayoutEffect(() => {
    currentEditor.current = editorSession;
    setEditorDialog((open) => (open === editorSession ? open : undefined));
    return () => {
      currentEditor.current = undefined;
    };
  }, [editorSession]);

  // DM mounts its native focus bar in a separate React root.
  useLayoutEffect(() => {
    const wrapper = anchor.current?.parentElement;
    setFocusBar(null);
    if (!wrapper || !showEditorEntry) return;
    let target: HTMLElement | null = null;
    const locate = () => {
      if (target && wrapper.contains(target)) return;
      target = wrapper.querySelector<HTMLElement>('[data-testid="mzs-focus"]');
      setFocusBar(target);
    };
    locate();
    const observer = new MutationObserver(locate);
    observer.observe(wrapper, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, [dm, showEditorEntry]);

  const prelabelPolicy = usePrelabelPolicy(projectId, { enabled: taskId != null && canRunPrelabel });
  const jobStartContext = useRef<string>();
  const openedPrelabelKey = useRef<string>();
  type TrackedJob = { id: string; context?: string };
  const [manual, setManual] = useState<TrackedJob>();
  const [opened, setOpened] = useState<TrackedJob>();
  const { data: manualJob } = useJob(manual && (!manual.context || manual.context === context) ? manual.id : undefined);
  const { data: openedJob } = useJob(opened?.context === context ? opened.id : undefined);
  const completed = (tracked?: TrackedJob, job?: Job) =>
    job &&
    tracked?.id === job.id &&
    (!tracked.context || tracked.context === context) &&
    ["succeeded", "partial_failed"].includes(job.state)
      ? job.id
      : undefined;
  const manualDone = completed(manual, manualJob);
  const openedDone = completed(opened, openedJob);

  // A manual batch may start on the list. Read only the currently open task,
  // once navigation has settled, even when a job finished during the prompt.
  useEffect(() => {
    if (taskId == null || !focus || focus.busy) return;
    focus.refreshPredictions().catch((error) => console.warn("Prediction refresh failed", error));
  }, [focus, taskId, taskGeneration, focus?.busy, manualDone, openedDone]);

  const openPrelabel = () => {
    jobStartContext.current = taskId == null ? undefined : context;
    setPrelabelOpen(true);
  };

  useEffect(() => {
    if (
      taskId == null ||
      !canRunPrelabel ||
      focus?.busy ||
      prelabelPolicy.isLoading ||
      !prelabelPolicy.data?.enabled ||
      prelabelPolicy.data.trigger !== "on_open"
    ) {
      return;
    }
    const key = `${projectId}:${taskId}:${focus?.task?.updated_at ?? taskGeneration}`;
    if (openedPrelabelKey.current === key) return;
    openedPrelabelKey.current = key;
    mzsRequest<Job>("POST", `/projects/${projectId}/tasks/${taskId}/prelabels`, {
      body: { reason: "on_open" },
      idempotencyKey: `on-open:${key}`,
    })
      .then(({ data }) => {
        if (data?.id && taskId === focus?.task?.id && taskGeneration === focus?.taskGeneration)
          setOpened({ id: data.id, context });
      })
      .catch(() => undefined);
  }, [
    focus,
    focus?.busy,
    canRunPrelabel,
    context,
    taskGeneration,
    prelabelPolicy.data,
    prelabelPolicy.isLoading,
    projectId,
    taskId,
  ]);
  /** 项目与任务计数在 DM 里是冻结 JSON，不会触发 observer：监听数据事件强制重读。 */
  const [, forceRefresh] = useReducer((value: number) => value + 1, 0);

  useEffect(() => {
    const handler = () => forceRefresh();
    dm.on?.("dataFetched", handler);
    dm.on?.("modeChanged", handler);
    return () => {
      dm.off?.("dataFetched", handler);
      dm.off?.("modeChanged", handler);
    };
  }, [dm]);

  const store = dm.store;
  const project = store?.project;
  const view = store?.currentView;
  const total = store?.taskStore?.total ?? 0;

  // 筛选保存在 DM 视图中；刷新、切换视图或在原生筛选器中清除后仍以实际值为准。
  const statusFilter = view?.filters.find((item) => item.filter?.id === QUICK_FILTER_ID && item.operator === "empty");
  const quick: QuickFilter = statusFilter ? (statusFilter.value ? "unlabeled" : "labeled") : "all";

  /**
   * 快捷筛选通过当前视图的过滤器表达（completed_at 为空 = 未标注），并走 DM 自己的保存路径：
   * 按列 id 查找已有行（不依赖引用），缺失时新建；改完操作符与取值后保存视图，由 saveView 重载数据。
   */
  const applyQuickFilter = (next: QuickFilter) => {
    const currentView = dm.store?.currentView;
    if (!currentView) return;
    if (currentView.isLockedByManager) {
      toast?.show({ message: t("dm.filterLocked"), type: ToastType.error });
      return;
    }

    try {
      const matching = currentView.filters.filter((item) => item.filter?.id === QUICK_FILTER_ID);

      // 快捷状态必须作独立 AND：视图是「或」且已有其它条件时拒绝叠加，
      // 否则会变成「有预测 OR 已完成」这类静默放宽（评审 P0-2）。
      const others = currentView.filters.filter((item) => item.filter?.id !== QUICK_FILTER_ID);
      if (next !== "all" && currentView.conjunction === "or" && others.length > 0) {
        toast?.show({ message: t("dm.filterConflict"), type: ToastType.error });
        return;
      }
      // 只保留一行，避免历史残留叠加成 AND。
      matching.slice(1).forEach((item) => item.delete());
      let filter = matching[0];

      if (next === "all") {
        filter?.delete();
        return;
      }

      if (!filter) {
        const filterType = currentView.availableFilters.find((type) => type.id === QUICK_FILTER_ID);
        if (!filterType) {
          toast?.show({ message: t("dm.filterFailed"), type: ToastType.error });
          return;
        }
        currentView.createFilter();
        filter = currentView.filters[currentView.filters.length - 1];
        filter.setFilter(filterType, false);
      }

      filter.setOperator("empty");
      filter.setValue(next === "unlabeled");
      currentView.save({ interaction: "filter" });
    } catch {
      toast?.show({
        message: currentView.isLockedByManager ? t("dm.filterLocked") : t("dm.filterFailed"),
        type: ToastType.error,
      });
    }
  };

  if (mode !== "explorer") {
    return (
      <>
        <span ref={anchor} hidden />
        {showEditorEntry &&
          focusBar &&
          createPortal(
            <Button
              type="primary"
              disabled={!editorSession}
              onClick={() => setEditorDialog(editorSession)}
              icon={<SparkleIcon size={DM_ACTION_ICON_SIZE} aria-hidden="true" />}
              data-testid="mzs-dm-editor-prelabel"
            >
              {t("dm.prelabel")}
            </Button>,
            focusBar,
          )}
        {editorSession && editorDialog === editorSession && (
          <PrelabelTriggerModal
            projectId={projectId}
            projectTitle={projectTitle}
            taskId={editorTaskId}
            open
            onOpenChange={(open) => {
              if (!open) setEditorDialog((dialog) => (dialog === editorSession ? undefined : dialog));
            }}
            onSubmitted={(id) => {
              // The request can resolve before React commits a navigation render.
              const { dm, focus, mode, taskId, taskGeneration, navigationGeneration, context } = editorSession;
              if (
                currentEditor.current === editorSession &&
                dm.focus === focus &&
                dm.store?.mode === mode &&
                !focus?.busy &&
                focus?.generation === navigationGeneration &&
                focus?.taskGeneration === taskGeneration &&
                focus?.task?.id === taskId
              ) {
                setManual({ id, context });
              }
            }}
          />
        )}
      </>
    );
  }

  const selectedIds = getExplicitSelection(view);
  const start = (scope: "all" | "filtered") => {
    localStorage.setItem("dm:labelstream:mode", scope);
    store?.startLabelStream?.();
  };
  const hasSelection = !!selectedIds?.length || !!view?.selected?.snapshot?.all;
  const createDelivery = () => {
    const ids = getExplicitSelection(dm.store?.currentView);
    if (canCreateDelivery && canDeliverSelection(ids)) onCreateDelivery?.(ids);
  };

  return (
    <>
      <div className="mzs-dm-bar" role="toolbar" aria-label={t("dm.bar")} data-testid="mzs-dm-bar">
        <div className="mzs-dm-bar__chips" role="group" aria-label={t("home.table.status")}>
          {(["all", "unlabeled", "labeled"] as const).map((key) => (
            <Button
              key={key}
              size="small"
              type={quick === key ? "primary" : "default"}
              onClick={() => applyQuickFilter(key)}
              aria-pressed={quick === key}
              data-testid={`mzs-dm-filter-${key}`}
            >
              {t(`dm.filter.${key}`)}
            </Button>
          ))}
        </div>

        <div className="mzs-dm-bar__actions">
          {has("annotations.create") && (
            <div className="mzs-dm-start">
              <Button
                type="primary"
                disabled={view?.target === "annotations" || (!total && !hasSelection)}
                onClick={() => start(hasSelection ? "all" : "filtered")}
                icon={<PlayIcon size={DM_ACTION_ICON_SIZE} aria-hidden="true" />}
                data-testid="mzs-dm-start"
              >
                {hasSelection ? (isZh ? "标注所选任务" : "Label selection") : t("dm.startLabeling")}
              </Button>
              <Dropdown
                trigger={["click"]}
                menu={{
                  items: [
                    {
                      key: "all",
                      label: hasSelection
                        ? isZh
                          ? "标注所选任务"
                          : "Label selection"
                        : isZh
                          ? "标注全部任务"
                          : "Label all tasks",
                      onClick: () => start("all"),
                    },
                    {
                      key: "filtered",
                      label: isZh ? "按当前视图标注" : "Label tasks as displayed",
                      disabled: !total,
                      onClick: () => start("filtered"),
                    },
                  ],
                }}
              >
                <Button
                  type="primary"
                  disabled={view?.target === "annotations" || (!project?.task_count && !total)}
                  aria-label={isZh ? "标注范围" : "Labeling scope"}
                  icon={<CaretDownIcon size={14} />}
                />
              </Dropdown>
            </div>
          )}
          {canRunPrelabel && (
            <Button
              onClick={openPrelabel}
              icon={<SparkleIcon size={DM_ACTION_ICON_SIZE} aria-hidden="true" />}
              data-testid="mzs-dm-prelabel"
            >
              {t("dm.prelabel")}
            </Button>
          )}
          {onCreateDelivery && canCreateDelivery && canDeliverSelection(selectedIds) && (
            <Button
              size="small"
              icon={<PackageIcon size={DM_ACTION_ICON_SIZE} aria-hidden="true" />}
              onClick={createDelivery}
              data-testid="mzs-dm-create-delivery"
            >
              {t("deliveries.create")}
            </Button>
          )}
        </div>

        {onCreateDelivery && canCreateDelivery && view?.selected?.snapshot?.all && (
          <Tag>{isZh ? "请逐项勾选要交付的任务" : "Select individual tasks to create a delivery"}</Tag>
        )}
        {onCreateDelivery && canCreateDelivery && (selectedIds?.length ?? 0) > 10_000 && (
          <Tag color="warning">{isZh ? "每次最多交付 10,000 个任务" : "Select at most 10,000 tasks per delivery"}</Tag>
        )}
        <Tag className="mzs-dm-bar__stats" data-testid="mzs-dm-stats">
          {t("dm.stats", {
            total: project?.task_count ?? total,
            finished: project?.finished_task_number ?? 0,
            annotations: store?.taskStore?.totalAnnotations ?? project?.annotation_count ?? 0,
            predictions: store?.taskStore?.totalPredictions ?? 0,
          })}
        </Tag>
      </div>

      <PrelabelTriggerModal
        projectId={projectId}
        projectTitle={projectTitle}
        open={prelabelOpen}
        onOpenChange={setPrelabelOpen}
        selectedTaskIds={selectedIds}
        onSubmitted={(id) => setManual({ id, context: jobStartContext.current })}
      />
    </>
  );
});
