import { useState } from "react";
import { Alert, Button, Card, Flex, Pagination, Progress, Spin, Typography, notification } from "antd5";
import { Link } from "react-router-dom";
import { useDismissTerminalJobs, useJobAction, useJobs, usePermissions, useProjects } from "../../api/hooks";
import { translateErrorCode, useI18n, type I18nKey } from "../../i18n";
import { zhCN } from "../../i18n/dictionary";
import type { Job, JobActionCode, JobKind, JobState } from "../../types";
import { EmptyState, FilterBar, StatusTag, type StatusTone } from "../../ui";
import { PageLayout } from "../PageLayout";
import { useErrorMessage } from "../StateViews";

const stateOptions = ["all", "active", "paused", "succeeded", "terminal", "failed"] as const;
type StateFilter = (typeof stateOptions)[number];

const stateFilters: Record<StateFilter, JobState[] | undefined> = {
  all: undefined,
  active: ["queued", "running", "pausing", "canceling"],
  paused: ["paused"],
  succeeded: ["succeeded"],
  terminal: ["canceled"],
  failed: ["failed", "partial_failed"],
};
const actions: JobActionCode[] = ["pause", "resume", "cancel", "retry", "dismiss"];
const stateTones: Record<JobState, StatusTone> = {
  queued: "processing",
  running: "processing",
  pausing: "warning",
  paused: "warning",
  canceling: "warning",
  canceled: "neutral",
  succeeded: "success",
  partial_failed: "error",
  failed: "error",
};
const pageSize = 50;

const batchPrelabelTitleKeys: ReadonlyMap<string, I18nKey> = new Map([
  ["selected", "jobs.prelabelTitle.selected"],
  ["unlabeled_without_prediction", "jobs.prelabelTitle.unlabeled_without_prediction"],
  ["unlabeled", "jobs.prelabelTitle.unlabeled"],
  ["all", "jobs.prelabelTitle.all"],
]);

const prelabelTitle = (title: string, t: ReturnType<typeof useI18n>["t"]) => {
  // Match the stored formats from mzs/prelabel/service.py. The project name is verbatim.
  const single = /^Prelabel task ([1-9]\d*) in ([\s\S]+)$/.exec(title);
  if (single) return t("jobs.prelabelTitle.single", { taskId: single[1], project: single[2] });

  const imported = /^Prelabel ([1-9]\d*) imported tasks in ([\s\S]+)$/.exec(title);
  if (imported) return t("jobs.prelabelTitle.imported", { count: imported[1], project: imported[2] });

  const batch = /^Prelabel ([a-z_]+) tasks in ([\s\S]+)$/.exec(title);
  const batchKey = batch && batchPrelabelTitleKeys.get(batch[1]);
  return batch && batchKey ? t(batchKey, { project: batch[2] }) : title;
};

const localizedJobTitle = ({ kind, title }: Job, t: ReturnType<typeof useI18n>["t"]) => {
  if (kind === "prelabel") return prelabelTitle(title, t);
  if (kind !== "maintenance") return title;
  const purge = /^Purge (tasks|annotations|predictions) in ([\s\S]+)$/.exec(title);
  if (!purge) return title;
  const action = `danger.${purge[1]}` as "danger.tasks" | "danger.annotations" | "danger.predictions";
  return t("jobs.maintenanceTitle", { project: purge[2], action: t(action) });
};

const numericId = (value: unknown) => {
  if (typeof value === "number" && Number.isSafeInteger(value) && value > 0) return String(value);
  if (typeof value === "string" && /^[1-9]\d{0,18}$/.test(value)) return value;
  return null;
};
const uuid = /^[\da-f]{8}-[\da-f]{4}-[\da-f]{4}-[\da-f]{4}-[\da-f]{12}$/i;

export const jobResult = (job: Pick<Job, "result_ref" | "kind" | "project_id">) => {
  const ref = job.result_ref;
  const projectId = numericId(job.project_id);
  const projectResult = (id: string) => ({ to: `/projects/${id}/data`, label: "jobs.viewResult" as const });
  if (!ref) return job.kind === "prelabel" && projectId ? projectResult(projectId) : null;

  switch (ref.type) {
    case "project": {
      const id = numericId(ref.id) ?? projectId;
      return id ? projectResult(id) : null;
    }
    case "task": {
      const taskId = numericId(ref.id);
      if (!projectId) return null;
      const result = projectResult(projectId);
      return taskId ? { ...result, to: `${result.to}?${new URLSearchParams({ task: taskId })}` } : result;
    }
    case "delivery": {
      const id = typeof ref.id === "string" && uuid.test(ref.id) ? ref.id : numericId(ref.id);
      return id
        ? { to: `/deliveries?${new URLSearchParams({ deliveryId: id })}`, label: "jobs.viewDelivery" as const }
        : null;
    }
    default:
      return null;
  }
};

export const TaskCenterContent = ({ compact = false }: { compact?: boolean }) => {
  const { isZh, t } = useI18n();
  const [notices, noticeHolder] = notification.useNotification();
  const errorMessage = useErrorMessage();
  const { has } = usePermissions();
  const canView = has("jobs.view");
  const canSeeMaintenance = has("projects.purge");
  const canSeeProjects = canView && has("projects.view");
  const [state, setState] = useState<StateFilter>("all");
  const [kind, setKind] = useState<JobKind | "all">("all");
  const [page, setPage] = useState(1);
  const selectedKind = kind === "maintenance" && !canSeeMaintenance ? "all" : kind;
  const projects = useProjects({ page_size: 100 }, { enabled: canSeeProjects });
  const projectTitles = new Map((projects.data?.results ?? []).map((project) => [project.id, project.title]));
  const jobs = useJobs(
    {
      state: stateFilters[state],
      ...(selectedKind === "all" ? {} : { kind: selectedKind }),
      ...(page === 1 ? {} : { page }),
      page_size: pageSize,
    },
    { enabled: canView },
  );
  const action = useJobAction();
  const dismiss = useDismissTerminalJobs();
  const kinds: (JobKind | "all")[] = ["all", "prelabel", "delivery"];
  if (canSeeMaintenance) kinds.push("maintenance");

  const act = async (job: Job, code: JobActionCode) => {
    try {
      await action.mutateAsync({ id: job.id, action: code, version: job.version });
      if (code === "dismiss") notices.info({ message: t("jobs.dismissed") });
    } catch (error) {
      notices.error({ message: errorMessage(error) });
    }
  };
  const clean = async () => {
    try {
      const result = await dismiss.mutateAsync();
      setPage(1);
      notices.info({ message: t("jobs.cleaned", { n: result.dismissed_count }) });
    } catch (error) {
      notices.error({ message: errorMessage(error) });
    }
  };

  if (!canView) return null;

  const controls = (
    <Flex gap={8} wrap="wrap">
      <Button
        size={compact ? "small" : "middle"}
        loading={dismiss.isLoading}
        disabled={action.isLoading}
        onClick={clean}
        data-testid="mzs-jobs-cleanup"
      >
        {t("jobs.cleanup")}
      </Button>
      <Button size={compact ? "small" : "middle"} onClick={() => jobs.refetch()} data-testid="mzs-jobs-refresh">
        {t("jobs.refresh")}
      </Button>
    </Flex>
  );

  const filters = (
    <Flex vertical={compact} justify={compact ? undefined : "center"} wrap="wrap" gap={8}>
      <FilterBar label={t("common.status")}>
        {stateOptions.map((option) => (
          <Button
            key={option}
            size="small"
            type={state === option ? "primary" : "default"}
            aria-pressed={state === option}
            data-testid={`mzs-jobs-state-${option}`}
            onClick={() => {
              setState(option);
              setPage(1);
            }}
          >
            {t(`jobs.filter.${option}`)}
          </Button>
        ))}
      </FilterBar>
      <FilterBar label={t("jobs.kind.all")}>
        {kinds.map((option) => (
          <Button
            key={option}
            size="small"
            type={selectedKind === option ? "primary" : "default"}
            aria-pressed={selectedKind === option}
            data-testid={`mzs-jobs-kind-${option}`}
            onClick={() => {
              setKind(option);
              setPage(1);
            }}
          >
            {t(`jobs.kind.${option}`)}
          </Button>
        ))}
      </FilterBar>
    </Flex>
  );

  const content = (
    <>
      {noticeHolder}
      <Flex vertical gap={12} style={compact ? { maxHeight: 420, overflowY: "auto" } : undefined}>
        {jobs.isLoading ? (
          <Flex justify="center" align="center" gap={8} role="status">
            <Spin size="small" />
            {t("common.loading")}
          </Flex>
        ) : jobs.isError ? (
          <Alert
            type="error"
            message={t("state.error.title")}
            data-testid="mzs-jobs-error"
            action={
              <Button size="small" onClick={() => jobs.refetch()}>
                {t("common.retry")}
              </Button>
            }
          />
        ) : !jobs.data?.results.length ? (
          <EmptyState description={t("jobs.empty")} data-testid="mzs-jobs-empty" />
        ) : (
          jobs.data.results.map((job) => {
            const result = has(job.result_ref?.type === "delivery" ? "deliveries.view" : "projects.view")
              ? jobResult(job)
              : null;
            const projectTitle = job.project_id ? projectTitles.get(job.project_id) : undefined;
            const projectPath = job.project_id && projectTitle ? `/projects/${job.project_id}/data` : null;
            const title = isZh ? localizedJobTitle(job, t) : job.title;
            const project = job.project_id ? (projectTitle ?? `#${job.project_id}`) : null;
            const maxPercent = job.kind === "delivery" && job.state !== "succeeded" ? 99 : 100;
            const percent =
              job.progress.total > 0
                ? Math.max(0, Math.min(maxPercent, Math.round((job.progress.processed / job.progress.total) * 100)))
                : 0;
            const phaseKey = `jobs.phase.${job.progress.phase}`;
            const phase = job.progress.phase
              ? t(Object.hasOwn(zhCN, phaseKey) ? (phaseKey as I18nKey) : "jobs.phase.unknown")
              : "";
            const details = [
              phase,
              translateErrorCode(job.error_code, ""),
              job.error_code && t("jobs.errorCode", { code: job.error_code }),
            ]
              .filter(Boolean)
              .join(" · ");
            return (
              <Card key={job.id} size={compact ? "small" : "default"} data-testid={`mzs-job-${job.number}`}>
                <Flex vertical gap={8}>
                  <Flex justify="space-between" align="center" gap={8} wrap="wrap">
                    <Typography.Text type="secondary">{job.number}</Typography.Text>
                    <StatusTag tone={stateTones[job.state]}>{t(`jobs.state.${job.state}`)}</StatusTag>
                  </Flex>
                  <Typography.Text strong>
                    {result && job.kind === "prelabel" ? (
                      <Link to={result.to} data-testid={`mzs-job-title-${job.number}`}>
                        {title}
                      </Link>
                    ) : (
                      <span data-testid={`mzs-job-title-${job.number}`}>{title}</span>
                    )}
                  </Typography.Text>
                  {project &&
                    (projectPath ? (
                      <Link to={projectPath} data-testid={`mzs-job-project-${job.number}`}>
                        <Typography.Text type="secondary">{project}</Typography.Text>
                      </Link>
                    ) : (
                      <Typography.Text type="secondary" data-testid={`mzs-job-project-${job.number}`}>
                        {project}
                      </Typography.Text>
                    ))}
                  <Flex align="center" gap={8} wrap={false} className="mzs-job-progress-row">
                    <Progress
                      percent={percent}
                      size="small"
                      format={() => `${percent}%`}
                      status={job.state === "succeeded" ? "success" : "normal"}
                      style={{ minWidth: 0, flex: "1 1 0%" }}
                    />
                    <Typography.Text
                      type="secondary"
                      className="mzs-job-progress-count"
                      style={{ flex: "none", whiteSpace: "nowrap", minWidth: 28, textAlign: "right" }}
                    >
                      {t("jobs.progress", { processed: job.progress.processed, total: job.progress.total })}
                    </Typography.Text>
                  </Flex>
                  {details && <Typography.Text type="secondary">{details}</Typography.Text>}
                  {job.state === "failed" && job.failure_reasons?.length ? (
                    <Alert
                      showIcon
                      type="error"
                      data-testid={"mzs-job-failure-details-" + job.number}
                      message={job.failure_reasons
                        .map(({ code, count }) =>
                          code === "UPSTREAM_UNREACHABLE"
                            ? t("jobs.failure.upstream", { count })
                            : t("jobs.failure.itemCode", { code, count }),
                        )
                        .join(" · ")}
                    />
                  ) : null}
                  <Flex align="center" wrap="wrap" gap={8}>
                    {result && (
                      <Link to={result.to} data-testid={`mzs-job-result-${job.number}`}>
                        {t(result.label)}
                      </Link>
                    )}
                    {actions
                      .filter((code) => job.allowed_actions.includes(code))
                      .map((code) => (
                        <Button
                          key={code}
                          size="small"
                          danger={code === "cancel" || code === "dismiss"}
                          disabled={action.isLoading || dismiss.isLoading}
                          onClick={() => act(job, code)}
                          data-testid={`mzs-job-${code}-${job.number}`}
                        >
                          {t(`jobs.action.${code}`)}
                        </Button>
                      ))}
                  </Flex>
                </Flex>
              </Card>
            );
          })
        )}
      </Flex>
      {(page > 1 || (jobs.data?.count ?? 0) > pageSize) && (
        <Pagination
          size="small"
          simple={compact}
          current={page}
          pageSize={pageSize}
          total={jobs.data?.count ?? page * pageSize}
          showSizeChanger={false}
          onChange={setPage}
        />
      )}
    </>
  );

  return compact ? (
    <Flex vertical gap={12} data-testid="mzs-task-center">
      <Flex justify="space-between" align="center" gap={8} wrap="wrap">
        <Typography.Text strong>{t("jobs.title")}</Typography.Text>
        {controls}
      </Flex>
      {filters}
      {content}
    </Flex>
  ) : (
    <PageLayout title={t("jobs.title")} actions={controls} data-testid="mzs-task-center">
      <Card>{filters}</Card>
      {content}
    </PageLayout>
  );
};
