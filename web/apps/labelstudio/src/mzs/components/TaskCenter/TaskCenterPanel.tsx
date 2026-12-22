/**
 * 全局任务中心（对照截图 09）：顶栏铃铛角标 + 面板（分类筛选、进度、合法动作、结果跳转）。
 *
 * 契约要点：
 * - 面板默认只显示预标注与交付两类；维护类需要 projects.purge，否则不下发也不展示。
 * - 按钮只按 allowed_actions 显示；执行时服务端会再校验一次。
 * - 轮询只在页面可见时进行，有活动任务时 3 秒、空闲时退避到 10 秒。
 * - dismiss / 清理只影响当前用户视图，不删除交付文件与审计记录。
 */

import { useMemo, useState } from "react";
import { Badge, Button, useToast, ToastType } from "@humansignal/ui";
import { ArrowClockwiseIcon, BroomIcon } from "@phosphor-icons/react";
import { Link } from "react-router-dom";
import { useDismissTerminalJobs, useJobAction, useJobs, usePermissions } from "../../api/hooks";
import { useErrorMessage } from "../StateViews";
import { translateErrorCode, useI18n, type I18nKey } from "../../i18n";
import { zhCN } from "../../i18n/dictionary";
import type { Job, JobKind, JobState } from "../../types";

export const ACTIVE_STATES: JobState[] = ["queued", "running", "pausing", "paused", "canceling"];

type StateFilter = "all" | "active" | "paused" | "succeeded" | "terminal" | "failed";

const STATE_FILTER_STATES: Record<StateFilter, JobState[] | undefined> = {
  all: undefined,
  // 面板「进行中」= queued/running/pausing/canceling（契约 §6.1）。
  active: ["queued", "running", "pausing", "canceling"],
  paused: ["paused"],
  succeeded: ["succeeded"],
  terminal: ["canceled"],
  failed: ["failed", "partial_failed"],
};

const STATE_FILTER_KEYS: StateFilter[] = ["all", "active", "paused", "succeeded", "terminal", "failed"];

const STATE_FILTER_LABEL: Record<StateFilter, I18nKey> = {
  all: "jobs.filter.all",
  active: "jobs.filter.active",
  paused: "jobs.filter.paused",
  succeeded: "jobs.filter.succeeded",
  terminal: "jobs.filter.terminal",
  failed: "jobs.filter.failed",
};

const STATE_LABEL: Record<JobState, I18nKey> = {
  queued: "jobs.state.queued",
  running: "jobs.state.running",
  pausing: "jobs.state.pausing",
  paused: "jobs.state.paused",
  canceling: "jobs.state.canceling",
  canceled: "jobs.state.canceled",
  succeeded: "jobs.state.succeeded",
  partial_failed: "jobs.state.partial_failed",
  failed: "jobs.state.failed",
};

const stateVariant = (state: JobState) => {
  if (state === "succeeded") return "positive" as const;
  if (state === "failed" || state === "partial_failed") return "negative" as const;
  if (state === "running" || state === "queued") return "primary" as const;
  if (state === "paused" || state === "pausing" || state === "canceling") return "warning" as const;
  return "neutral" as const;
};

/** 顶栏铃铛角标：活动任务数。 */
export const useActiveJobCount = (enabled: boolean) => {
  const query = useJobs({ page_size: 100 }, { enabled });
  const count = useMemo(
    () => (query.data?.results ?? []).filter((job) => ACTIVE_STATES.includes(job.state)).length,
    [query.data],
  );
  return { count, isLoading: query.isLoading, isError: query.isError };
};

export const TaskCenterPanel = () => {
  const { t } = useI18n();
  const toast = useToast();
  const errorMessage = useErrorMessage();
  const { has } = usePermissions();

  const [stateFilter, setStateFilter] = useState<StateFilter>("all");
  const [kindFilter, setKindFilter] = useState<JobKind | "all">("all");

  const canSeeMaintenance = has("projects.purge");
  const jobAction = useJobAction();
  const dismissTerminal = useDismissTerminalJobs();

  const states = STATE_FILTER_STATES[stateFilter];
  const params = useMemo(
    () => ({
      state: states,
      ...(kindFilter === "all" ? {} : { kind: kindFilter }),
      page_size: 50,
    }),
    [states, kindFilter],
  );

  const jobsQuery = useJobs(params, { enabled: has("jobs.view") });
  const jobs = jobsQuery.data?.results ?? [];

  const kinds: (JobKind | "all")[] = canSeeMaintenance
    ? ["all", "prelabel", "delivery", "maintenance"]
    : ["all", "prelabel", "delivery"];

  const act = async (job: Job, action: "pause" | "resume" | "cancel" | "retry" | "dismiss") => {
    try {
      await jobAction.mutateAsync({ id: job.id, action, version: job.version });
      if (action === "dismiss") {
        toast?.show({ message: t("jobs.dismissed"), type: ToastType.info });
      }
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  const cleanup = async () => {
    try {
      const result = await dismissTerminal.mutateAsync();
      toast?.show({ message: t("jobs.cleaned", { n: result.dismissed_count }), type: ToastType.info });
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  const resultLink = (job: Job): { to: string; label: string } | null => {
    const ref = job.result_ref;
    if (!ref) return null;
    if (ref.type === "project" && job.project_id) {
      return { to: `/projects/${job.project_id}`, label: t("jobs.viewResult") };
    }
    if (ref.type === "task" && job.project_id) {
      return { to: `/projects/${job.project_id}/data?task=${ref.id}`, label: t("jobs.viewResult") };
    }
    if (ref.type === "delivery") {
      return { to: "/deliveries", label: t("jobs.viewDelivery") };
    }
    return null;
  };

  const progressPercent = (job: Job) => {
    if (job.progress.total <= 0) return 0;
    // 未发布的交付不显示 100%（契约 §6.1）。
    if (job.kind === "delivery" && job.state !== "succeeded") {
      return Math.min(99, Math.round((job.progress.processed / job.progress.total) * 100));
    }
    return Math.round((job.progress.processed / job.progress.total) * 100);
  };

  return (
    <div
      className="flex flex-col w-[464px] max-w-[92vw] gap-tight py-tight text-sm bg-[var(--mzs-topbar-bg)] text-neutral-content"
      data-testid="mzs-task-center"
    >
      <div className="flex items-center justify-between gap-tight px-4 pt-3 pb-2">
        <span className="text-base font-semibold">{t("jobs.title")}</span>
        <div className="flex items-center gap-tightest">
          <Button
            look="ghost"
            variant="neutral"
            size="small"
            leading={<BroomIcon className="w-4 h-4" />}
            onClick={cleanup}
            disabled={dismissTerminal.isPending}
            data-testid="mzs-jobs-cleanup"
          >
            {t("jobs.cleanup")}
          </Button>
          <Button
            look="ghost"
            variant="neutral"
            size="small"
            onClick={() => jobsQuery.refetch()}
            aria-label={t("jobs.refresh")}
            data-testid="mzs-jobs-refresh"
          >
            <ArrowClockwiseIcon className="w-4 h-4" />
          </Button>
        </div>
      </div>

      <div className="flex flex-wrap gap-tightest px-4 pb-2">
        {STATE_FILTER_KEYS.map((key) => (
          <Button
            key={key}
            look="ghost"
            size="small"
            variant="neutral"
            className={`px-2 h-6 text-xs ${
              stateFilter === key
                ? "bg-[var(--mzs-brand)] text-[var(--mzs-brand-ink)]"
                : "text-neutral-content-subtle hover:bg-neutral-surface-inset"
            }`}
            aria-pressed={stateFilter === key}
            onClick={() => setStateFilter(key)}
            data-testid={`mzs-jobs-state-${key}`}
          >
            {t(STATE_FILTER_LABEL[key])}
          </Button>
        ))}
      </div>

      {kinds.length > 2 && (
        <div className="flex flex-wrap gap-tightest px-4 pb-2">
          {kinds.map((kind) => (
            <Button
              key={kind}
              look="ghost"
              size="small"
              variant="neutral"
              className={`px-2 h-6 text-xs ${
                kindFilter === kind
                  ? "bg-[var(--mzs-brand)] text-[var(--mzs-brand-ink)]"
                  : "text-neutral-content-subtle hover:bg-neutral-surface-inset"
              }`}
              aria-pressed={kindFilter === kind}
              onClick={() => setKindFilter(kind)}
              data-testid={`mzs-jobs-kind-${kind}`}
            >
              {t(`jobs.kind.${kind}`)}
            </Button>
          ))}
        </div>
      )}

      <div className="flex flex-col gap-tight max-h-[420px] overflow-y-auto px-4 pb-4">
        {jobsQuery.isLoading ? (
          <p className="text-sm text-neutral-content-subtle">{t("common.loading")}</p>
        ) : jobsQuery.isError ? (
          <p className="text-sm text-negative-content" data-testid="mzs-jobs-error">
            {t("state.error.title")}
          </p>
        ) : jobs.length === 0 ? (
          <p className="text-sm text-neutral-content-subtle" data-testid="mzs-jobs-empty">
            {t("jobs.empty")}
          </p>
        ) : (
          jobs.map((job) => {
            const link = resultLink(job);
            const percent = progressPercent(job);
            const phaseKey = `jobs.phase.${job.progress.phase}`;
            const phaseLabel = job.progress.phase
              ? t(Object.hasOwn(zhCN, phaseKey) ? (phaseKey as I18nKey) : "jobs.phase.unknown")
              : "";
            const errorLabel = job.error_code ? t("jobs.errorCode", { code: job.error_code }) : "";
            const details = [phaseLabel, translateErrorCode(job.error_code, ""), errorLabel]
              .filter(Boolean)
              .join(" · ");
            return (
              <article
                key={job.id}
                className="flex flex-col gap-tightest rounded-small border border-[var(--mzs-divider)] p-tight"
                data-testid={`mzs-job-${job.number}`}
              >
                <div className="flex items-center justify-between gap-tight">
                  <span className="text-xs text-neutral-content-subtle">{job.number}</span>
                  <Badge variant={stateVariant(job.state)}>{t(STATE_LABEL[job.state])}</Badge>
                </div>
                <span className="text-sm font-medium truncate">{job.title}</span>
                {job.project_id && <span className="text-xs text-neutral-content-subtler">#{job.project_id}</span>}

                <div className="flex items-center gap-tightest">
                  <div className="h-1.5 flex-1 rounded-small bg-neutral-surface-inset overflow-hidden">
                    <div
                      className={`h-full ${job.state === "succeeded" ? "bg-[var(--mzs-brand)]" : "bg-neutral-content-subtler"}`}
                      style={{ width: `${percent}%` }}
                    />
                  </div>
                  <span className="text-xs tabular-nums text-neutral-content-subtle">
                    {t("jobs.progress", { processed: job.progress.processed, total: job.progress.total })}
                  </span>
                </div>

                <div className="flex items-center justify-between gap-tight">
                  <span className="text-xs text-neutral-content-subtler">{details}</span>
                  <div className="flex items-center gap-tightest">
                    {link && (
                      <Link
                        to={link.to}
                        className="text-xs text-primary-content hover:underline"
                        data-testid={`mzs-job-result-${job.number}`}
                      >
                        {link.label}
                      </Link>
                    )}
                    {job.allowed_actions.includes("pause") && (
                      <Button
                        look="ghost"
                        variant="primary"
                        size="small"
                        className="px-tightest h-6"
                        onClick={() => act(job, "pause")}
                        data-testid={`mzs-job-pause-${job.number}`}
                      >
                        {t("jobs.action.pause")}
                      </Button>
                    )}
                    {job.allowed_actions.includes("resume") && (
                      <Button
                        look="ghost"
                        variant="primary"
                        size="small"
                        className="px-tightest h-6"
                        onClick={() => act(job, "resume")}
                        data-testid={`mzs-job-resume-${job.number}`}
                      >
                        {t("jobs.action.resume")}
                      </Button>
                    )}
                    {job.allowed_actions.includes("cancel") && (
                      <Button
                        look="ghost"
                        variant="negative"
                        size="small"
                        className="px-tightest h-6"
                        onClick={() => act(job, "cancel")}
                        data-testid={`mzs-job-cancel-${job.number}`}
                      >
                        {t("jobs.action.cancel")}
                      </Button>
                    )}
                    {job.allowed_actions.includes("retry") && (
                      <Button
                        look="ghost"
                        variant="primary"
                        size="small"
                        className="px-tightest h-6"
                        onClick={() => act(job, "retry")}
                        data-testid={`mzs-job-retry-${job.number}`}
                      >
                        {t("jobs.action.retry")}
                      </Button>
                    )}
                    {job.allowed_actions.includes("dismiss") && (
                      <Button
                        look="ghost"
                        variant="negative"
                        size="small"
                        className="px-tightest h-6"
                        onClick={() => act(job, "dismiss")}
                        data-testid={`mzs-job-dismiss-${job.number}`}
                      >
                        {t("jobs.action.dismiss")}
                      </Button>
                    )}
                  </div>
                </div>
              </article>
            );
          })
        )}
      </div>
    </div>
  );
};
