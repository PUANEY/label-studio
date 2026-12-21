/**
 * 首页概览看板（对照截图 01）：四卡、最近项目、14 日趋势、跳转与新建。
 * 数据来自 GET /api/mzs/v1/overview；统计口径见 §5.2，前端不自行换算完成率或存储。
 */

import { useMemo } from "react";
import { Link } from "react-router-dom";
import {
  Badge,
  Button,
  buttonVariant,
  Card,
  DataTable,
  Typography,
  type ExtendedDataTableColumnDef,
} from "@humansignal/ui";
import { FolderSimplePlusIcon } from "@phosphor-icons/react";
import { useOverview, usePermissions } from "../../api/hooks";
import { ErrorState, LoadingState, NoPermissionState } from "../../components/StateViews";
import { TrendChart } from "../../components/TrendChart";
import { formatBytes, formatDateTime, formatNumber, useI18n, type I18nKey } from "../../i18n";
import type { ProjectStatus, ProjectSummary } from "../../types";

const STATUS_VARIANT: Record<ProjectStatus, "neutral" | "primary" | "positive"> = {
  pending: "neutral",
  in_progress: "primary",
  completed: "positive",
};

const StatCard = ({
  label,
  value,
  hint,
  children,
}: {
  label: string;
  value: string;
  hint?: string;
  children?: React.ReactNode;
}) => (
  <Card size="compact" className="flex flex-col gap-tight">
    <span className="text-sm text-neutral-content-subtle">{label}</span>
    <Typography variant="headline" size="medium" className="text-2xl font-semibold">
      {value}
    </Typography>
    {children}
    {hint && <span className="text-xs text-neutral-content-subtler">{hint}</span>}
  </Card>
);

const ProgressBar = ({ value, tone = "brand" }: { value: number; tone?: "brand" | "positive" }) => (
  <div className="w-full h-1.5 rounded-full bg-neutral-border-subtler overflow-hidden" aria-hidden="true">
    <div
      className={`h-full rounded-full ${tone === "positive" ? "bg-positive-surface" : "bg-[var(--mzs-brand)]"}`}
      style={{ width: `${Math.min(100, Math.max(0, value))}%` }}
    />
  </div>
);

export const OverviewPage = ({ onCreateProject }: { onCreateProject: () => void }) => {
  const { t } = useI18n();
  const { has, isLoading: accessLoading } = usePermissions();
  const canView = has("dashboard.view");
  const { data, isLoading, isError, error, refetch } = useOverview({ enabled: canView });

  const columns = useMemo<ExtendedDataTableColumnDef<ProjectSummary>[]>(
    () => [
      {
        id: "title",
        header: t("home.table.name"),
        size: 320,
        cell: ({ row }) => (
          <Link
            to={`/projects/${row.original.id}/data`}
            data-external
            className="text-primary-content hover:underline truncate"
            title={row.original.title}
          >
            {row.original.title}
          </Link>
        ),
      },
      {
        id: "total",
        header: t("home.table.total"),
        size: 90,
        cell: ({ row }) => <span className="tabular-nums">{formatNumber(row.original.total)}</span>,
      },
      {
        id: "progress",
        header: t("home.table.progress"),
        size: 220,
        cell: ({ row }) => {
          const { total, finished, status } = row.original;
          const percent = total > 0 ? (finished / total) * 100 : 0;
          return (
            <div className="flex items-center gap-tight w-full">
              <ProgressBar value={percent} tone={status === "completed" ? "positive" : "brand"} />
              <span className="text-xs text-neutral-content-subtler tabular-nums shrink-0">
                {finished}/{total}
              </span>
            </div>
          );
        },
      },
      {
        id: "status",
        header: t("home.table.status"),
        size: 110,
        cell: ({ row }) => (
          <Badge variant={STATUS_VARIANT[row.original.status]}>
            {t(`project.status.${row.original.status}` as I18nKey)}
          </Badge>
        ),
      },
      {
        id: "actions",
        header: t("home.table.actions"),
        size: 110,
        cell: ({ row }) => (
          <Link
            to={`/projects/${row.original.id}/data`}
            data-external
            className="text-primary-content hover:underline"
            data-testid={`mzs-enter-data-${row.original.id}`}
          >
            {t("home.enterData")}
          </Link>
        ),
      },
    ],
    [t],
  );

  if (accessLoading) return <LoadingState rows={6} />;
  if (!canView) return <NoPermissionState />;
  if (isLoading) return <LoadingState rows={6} />;
  if (isError || !data) return <ErrorState error={error} onRetry={() => refetch()} />;

  const completionPercent = data.completion_rate === null ? null : Math.round(data.completion_rate * 100);
  const storage = data.storage;
  const storageValue = storage.bytes === null ? t("home.card.storageUnknown") : formatBytes(storage.bytes);

  return (
    <div className="flex flex-col gap-wide p-wide" data-testid="mzs-overview">
      <div className="flex flex-wrap items-center justify-between gap-tight">
        <Typography variant="headline" size="small" className="text-xl font-semibold">
          {t("home.title")}
        </Typography>
        <div className="flex items-center gap-tight">
          {has("projects.view") && (
            <Link to="/projects" data-external className={buttonVariant({ look: "outlined", variant: "neutral" })}>
              {t("home.viewAllProjects")}
            </Link>
          )}
          {has("projects.create") && (
            <Button onClick={onCreateProject} leading={<FolderSimplePlusIcon />} data-testid="mzs-create-project">
              {t("home.createProject")}
            </Button>
          )}
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-wide">
        <StatCard
          label={t("home.card.projects")}
          value={formatNumber(data.project_count)}
          hint={t("home.card.projectsActive", { n: formatNumber(data.active_project_count) })}
        />
        <StatCard
          label={t("home.card.tasks")}
          value={formatNumber(data.task_count)}
          hint={t("home.card.tasksFinished", { n: formatNumber(data.finished_task_count) })}
        />
        <StatCard
          label={t("home.card.completion")}
          value={completionPercent === null ? "—" : `${completionPercent}%`}
          hint={completionPercent === null ? t("home.card.completionEmpty") : undefined}
        >
          {completionPercent !== null && <ProgressBar value={completionPercent} />}
        </StatCard>
        <StatCard
          label={t("home.card.storage")}
          value={storageValue}
          hint={
            storage.file_count === null
              ? t(`home.storage.${storage.coverage}` as I18nKey)
              : `${t("home.card.storageFiles", { n: formatNumber(storage.file_count) })} · ${t(
                  `home.storage.${storage.coverage}` as I18nKey,
                )}`
          }
        />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_380px] gap-wide items-start">
        <Card
          size="compact"
          title={
            <div className="flex items-center justify-between gap-tight">
              <span>{t("home.recent")}</span>
              {has("projects.view") && (
                <Link to="/projects" data-external className="text-sm font-normal text-primary-content hover:underline">
                  {t("home.viewAll")}
                </Link>
              )}
            </div>
          }
        >
          <DataTable
            data={data.recent_projects}
            columns={columns}
            enableSorting={false}
            layoutScroll="page"
            getRowId={(row) => String(row.id)}
            emptyState={{
              title: t("home.empty.title"),
              description: t("home.empty.description"),
              actions: has("projects.create") ? (
                <Button onClick={onCreateProject}>{t("home.createProject")}</Button>
              ) : undefined,
            }}
            dataTestId="mzs-recent-projects"
          />
        </Card>

        <Card size="compact" title={t("home.trend")}>
          <TrendChart points={data.trend} />
          <p className="mt-tight text-xs text-neutral-content-subtler">
            {storage.as_of
              ? t("home.storage.asOf", { time: formatDateTime(storage.as_of) })
              : t("home.storage.unavailable")}
            {" · "}
            {t("home.timezone", { tz: data.timezone })}
          </p>
        </Card>
      </div>
    </div>
  );
};
