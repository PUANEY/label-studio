/**
 * 项目列表（对照截图 02）：搜索、状态筛选、进度与状态、创建人/时间、进入项目 / 设置 / 删除。
 * 数据来自 GET /api/mzs/v1/projects（q / status / page / page_size，默认 30）。
 */

import { useEffect, useMemo, useState } from "react";
import { Link, useHistory, useLocation } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import {
  Button,
  DataTable,
  Input,
  ModalWindow,
  SearchInput,
  Select,
  Typography,
  useToast,
  ToastType,
  type ExtendedDataTableColumnDef,
} from "@humansignal/ui";
import { FolderSimplePlusIcon } from "@phosphor-icons/react";
import { useAPI } from "../../../providers/ApiProvider";
import { mzsRequest } from "../../api";
import { MzsApiError } from "../../api/client";
import { mzsKeys, useMzsMode, usePermissions, useProjects, useStartWorkbench } from "../../api/hooks";
import { ErrorState, LoadingState, NoPermissionState, useErrorMessage } from "../../components/StateViews";
import { ProgressCell, StatusBadge } from "../../components/ProjectBits";
import { formatDateTime, formatNumber, useI18n } from "../../i18n";
import type { ProjectStatus, ProjectSummary } from "../../types";
import { RowAction, TableFooter } from "../System/shared";
import { ProjectSettingsModal } from "./ProjectSettingsModal";

const PAGE_SIZE_DEFAULT = 30;

/** 原生接口的错误结果（旧 envelope：{detail, code}）转成可按 code 翻译的 MzsApiError。 */
const nativeRejection = (result: { status?: number; error?: string; response?: Record<string, unknown> }) =>
  new MzsApiError({
    status: result.status ?? 0,
    code: String(result.response?.code ?? ""),
    message: String(result.response?.detail ?? result.error ?? ""),
  });

export const ProjectsListPage = () => {
  const { t } = useI18n();
  const history = useHistory();
  const queryClient = useQueryClient();
  const api = useAPI();
  const toast = useToast();
  const errorMessage = useErrorMessage();
  const { isMock } = useMzsMode();
  const { has, isLoading: accessLoading } = usePermissions();
  const canView = has("projects.view");
  const canCreate = has("projects.create");
  const canChange = has("projects.change");
  const canDelete = has("projects.delete");

  // 筛选与分页写进 URL：刷新、返回、分享都保留（审计 P1-4）。
  const location = useLocation();
  const initial = useMemo(() => new URLSearchParams(location.search), []);
  const [query, setQuery] = useState(() => initial.get("q") ?? "");
  const [status, setStatus] = useState<ProjectStatus | "">(() => {
    const value = initial.get("status");
    return value === "pending" || value === "in_progress" || value === "completed" ? value : "";
  });
  const [page, setPage] = useState(() => Math.max(1, Number(initial.get("page") ?? 1) || 1));
  const [pageSize, setPageSize] = useState(() =>
    Math.min(100, Math.max(1, Number(initial.get("page_size") ?? PAGE_SIZE_DEFAULT) || PAGE_SIZE_DEFAULT)),
  );
  const [settingsProjectId, setSettingsProjectId] = useState<number | null>(null);
  const [deleting, setDeleting] = useState<ProjectSummary | null>(null);
  const [deleteName, setDeleteName] = useState("");
  const [deleteBusy, setDeleteBusy] = useState(false);
  /** 删除被后端拒绝时的可翻译错误，直接显示在弹窗里（弹窗保持打开）。 */
  const [deleteError, setDeleteError] = useState<string | null>(null);

  useEffect(() => {
    const next = new URLSearchParams();
    if (query.trim()) next.set("q", query.trim());
    if (status) next.set("status", status);
    if (page > 1) next.set("page", String(page));
    if (pageSize !== PAGE_SIZE_DEFAULT) next.set("page_size", String(pageSize));
    const search = next.toString();
    if (search !== location.search.replace(/^\?/, "")) {
      history.replace({ pathname: location.pathname, search });
    }
  }, [query, status, page, pageSize]);

  const params = useMemo(
    () => ({
      q: query.trim() || undefined,
      status: status === "" ? undefined : status,
      page,
      page_size: pageSize,
    }),
    [query, status, page, pageSize],
  );

  const projectsQuery = useProjects(params, { enabled: canView });
  const startWorkbench = useStartWorkbench();

  /** 显式进入：幂等记录 started_at；统计记录失败不阻断进入数据管理。 */
  const recordEntry = (project: ProjectSummary) => {
    startWorkbench.mutateAsync({ id: project.id }).catch(() => undefined);
  };

  const enterProject = (project: ProjectSummary) => {
    recordEntry(project);
    history.push(`/projects/${project.id}/data`);
  };

  const confirmDelete = async () => {
    // AC-03-09：删除项目必须输入项目名确认；后端在定开强制模式下按 project_name 与当前项目名校验。
    if (!deleting || deleteName.trim() !== deleting.title) return;
    setDeleteBusy(true);
    setDeleteError(null);
    try {
      const body = { project_name: deleteName.trim() };
      if (isMock) {
        await mzsRequest("DELETE", `/projects/${deleting.id}`, { body });
      } else {
        // 契约里删除项目仍走原生接口；callApi 不抛错，失败结果在这里转成错误。
        const result = await api.callApi("deleteProject", { params: { pk: deleting.id }, body, suppressError: true });
        if (!result || result.error) throw nativeRejection(result ?? {});
      }
      toast?.show({ message: t("projects.deleted", { name: deleting.title }), type: ToastType.info });
      setDeleting(null);
      setDeleteName("");
      setDeleteError(null);
      queryClient.invalidateQueries({ queryKey: ["mzs", "projects"] });
      queryClient.invalidateQueries({ queryKey: mzsKeys.overview });
    } catch (error) {
      // 名称不一致或项目仍在维护：列表可能已过期（如项目被改名），刷新后由用户重新确认。
      queryClient.invalidateQueries({ queryKey: ["mzs", "projects"] });
      // 弹窗保持打开，把可翻译的错误显示在弹窗里（测试环境没有 toast）。
      setDeleteError(errorMessage(error));
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    } finally {
      setDeleteBusy(false);
    }
  };

  const columns = useMemo<ExtendedDataTableColumnDef<ProjectSummary>[]>(
    () => [
      {
        id: "title",
        header: t("projects.column.name"),
        size: 170,
        cell: ({ row }) => (
          <div className="flex items-center gap-tight min-w-0">
            {/* 项目颜色是用户数据，用 SVG 属性承载，避免内联 style。 */}
            <svg className="w-2 h-2 shrink-0 text-neutral-border-subtle" viewBox="0 0 8 8" aria-hidden="true">
              <circle
                cx="4"
                cy="4"
                r="3.5"
                fill={row.original.color ?? "transparent"}
                stroke="currentColor"
                strokeWidth="1"
              />
            </svg>
            <Link
              to={`/projects/${row.original.id}/data`}
              data-external
              className="text-primary-content hover:underline truncate"
              title={row.original.title}
              onClick={() => recordEntry(row.original)}
              data-testid={`mzs-project-open-${row.original.id}`}
            >
              {row.original.title}
            </Link>
          </div>
        ),
      },
      {
        id: "description",
        header: t("projects.column.description"),
        size: 120,
        cell: ({ row }) => (
          <span className="text-neutral-content-subtle truncate" title={row.original.description}>
            {row.original.description || "—"}
          </span>
        ),
      },
      {
        id: "total",
        header: t("projects.column.total"),
        size: 55,
        cell: ({ row }) => <span className="tabular-nums">{formatNumber(row.original.total)}</span>,
      },
      {
        id: "progress",
        header: t("projects.column.progress"),
        size: 120,
        cell: ({ row }) => (
          <ProgressCell total={row.original.total} finished={row.original.finished} status={row.original.status} />
        ),
      },
      {
        id: "status",
        header: t("home.table.status"),
        size: 80,
        cell: ({ row }) => <StatusBadge status={row.original.status} />,
      },
      {
        id: "creator",
        header: t("projects.column.creator"),
        size: 90,
        cell: ({ row }) => <span className="truncate">{row.original.creator?.display_name ?? "—"}</span>,
      },
      {
        id: "created_at",
        header: t("projects.column.createdAt"),
        size: 100,
        cell: ({ row }) => (
          <span className="text-neutral-content-subtle">{formatDateTime(row.original.created_at)}</span>
        ),
      },
      {
        id: "actions",
        header: t("common.actions"),
        size: 180,
        cell: ({ row }) => (
          <div className="flex items-center gap-tightest">
            <RowAction onClick={() => enterProject(row.original)} testId={`mzs-project-enter-${row.original.id}`}>
              {t("projects.enter")}
            </RowAction>
            {/* 无权限的操作不渲染（标注员只看到「进入项目」）。 */}
            {canChange && (
              <RowAction
                onClick={() => setSettingsProjectId(row.original.id)}
                testId={`mzs-project-settings-${row.original.id}`}
              >
                {t("projects.settings")}
              </RowAction>
            )}
            {canDelete && (
              <RowAction
                danger
                onClick={() => {
                  setDeleting(row.original);
                  setDeleteName("");
                }}
                testId={`mzs-project-delete-${row.original.id}`}
              >
                {t("common.delete")}
              </RowAction>
            )}
          </div>
        ),
      },
    ],
    [t, canChange, canDelete],
  );

  if (accessLoading) return <LoadingState rows={6} />;
  if (!canView) return <NoPermissionState />;

  const data = projectsQuery.data;

  return (
    <div className="mzs-projects-page flex flex-col gap-wide p-wide" data-testid="mzs-projects-page">
      <div className="flex flex-wrap items-center justify-between gap-tight">
        <Typography variant="headline" size="small" className="text-xl font-semibold">
          {t("projects.title")}
        </Typography>
        {canCreate && (
          <Button
            onClick={() => history.push("/projects/create")}
            leading={<FolderSimplePlusIcon />}
            data-testid="mzs-projects-create"
          >
            {t("projects.create")}
          </Button>
        )}
      </div>

      <div className="bg-neutral-background border border-neutral-border rounded-lg p-wide flex flex-col gap-wide">
        <div className="mzs-project-filters flex flex-wrap items-center gap-tight">
          <SearchInput
            size="small"
            value={query}
            placeholder={t("projects.search")}
            onChange={(event) => {
              setQuery(event.target.value);
              setPage(1);
            }}
            data-testid="mzs-projects-search"
          />
          <Select
            size="small"
            value={status}
            options={[
              { value: "" as const, label: t("common.allStatus") },
              { value: "pending" as const, label: t("project.status.pending") },
              { value: "in_progress" as const, label: t("project.status.in_progress") },
              { value: "completed" as const, label: t("project.status.completed") },
            ]}
            onChange={(value: ProjectStatus | "") => {
              setStatus(value);
              setPage(1);
            }}
            dataTestid="mzs-projects-status-filter"
            className="mzs-project-status-filter"
            aria-label={t("home.table.status")}
          />
        </div>

        {projectsQuery.isLoading ? (
          <LoadingState rows={6} />
        ) : projectsQuery.isError ? (
          <ErrorState error={projectsQuery.error} onRetry={() => projectsQuery.refetch()} />
        ) : (
          <DataTable
            data={data?.results ?? []}
            columns={columns}
            enableSorting={false}
            layoutScroll="page"
            getRowId={(row) => String(row.id)}
            emptyState={{
              title: t("projects.empty.title"),
              description: t("projects.empty.description"),
              actions: canCreate ? (
                <Button onClick={() => history.push("/projects/create")}>{t("projects.create")}</Button>
              ) : undefined,
            }}
            className="mzs-projects-table"
            dataTestId="mzs-projects-table"
          />
        )}

        {data && (
          <TableFooter
            total={data.count}
            page={page}
            pageSize={pageSize}
            onPageChange={setPage}
            onPageSizeChange={(next) => {
              setPageSize(next);
              setPage(1);
            }}
          />
        )}
      </div>

      {settingsProjectId !== null && (
        <ProjectSettingsModal projectId={settingsProjectId} onClose={() => setSettingsProjectId(null)} />
      )}

      <ModalWindow
        open={deleting !== null}
        onOpenChange={(open) => {
          if (!open) {
            setDeleting(null);
            setDeleteName("");
          }
        }}
        title={t("projects.deleteTitle")}
        size="small"
        dataTestId="mzs-project-delete-dialog"
        footer={
          <div className="flex justify-end gap-tight">
            <Button
              look="outlined"
              variant="neutral"
              onClick={() => {
                setDeleting(null);
                setDeleteName("");
              }}
            >
              {t("common.cancel")}
            </Button>
            <Button
              variant="negative"
              disabled={!deleting || deleteName.trim() !== deleting.title}
              onClick={confirmDelete}
              waiting={deleteBusy}
              data-testid="mzs-project-delete-confirm"
            >
              {t("common.delete")}
            </Button>
          </div>
        }
      >
        {deleting && (
          <div className="flex flex-col gap-wide">
            <p className="text-sm">{t("projects.deleteConfirm", { name: deleting.title })}</p>
            <label className="flex flex-col gap-tightest text-sm">
              <span>
                {t("danger.confirmLabel")}：<strong>{deleting.title}</strong>
              </span>
              <Input
                value={deleteName}
                onChange={(event) => setDeleteName(event.target.value)}
                data-testid="mzs-project-delete-name"
              />
              {deleteName.trim() !== "" && deleteName.trim() !== deleting.title && (
                <span className="text-xs text-negative-content">{t("danger.confirmMismatch")}</span>
              )}
              {deleteError && (
                <span className="text-xs text-negative-content" role="alert" data-testid="mzs-project-delete-error">
                  {deleteError}
                </span>
              )}
            </label>
          </div>
        )}
      </ModalWindow>
    </div>
  );
};
