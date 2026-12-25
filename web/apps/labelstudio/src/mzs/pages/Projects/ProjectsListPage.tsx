import { useUpdatePageTitle } from "@humansignal/core";
import { useRef, useState } from "react";
import { Link, useHistory, useLocation } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { useAPI } from "../../../providers/ApiProvider";
import { mzsRequest } from "../../api";
import { MzsApiError } from "../../api/client";
import { invalidateProject, useMzsMode, usePermissions, useProjects, useStartWorkbench } from "../../api/hooks";
import { ErrorState, LoadingState, NoPermissionState, useErrorMessage } from "../../components/StateViews";
import { ProgressCell, StatusBadge } from "../../components/ProjectBits";
import { ProjectColorDot } from "../../components/ProjectColor/ProjectColorPicker";
import { formatDateTime, formatNumber, useI18n } from "../../i18n";
import { mzsRoutes, readProjectSettingsQuery, writeProjectSettingsQuery } from "../../routes";
import type { ProjectStatus, ProjectSummary } from "../../types";
import { DataTable, EmptyState, FilterBar, ShellOverlay, useMzsAntApp } from "../../ui";
import { PageLayout } from "../../components/PageLayout";
import { Button, Card, Input, PlusOutlined, Select, Space, type TableColumnsType } from "../../ui/antd";
import { ProjectSettingsModal } from "./ProjectSettingsModal";

const PAGE_SIZE_DEFAULT = 30;
const positiveInteger = (value: string | null, fallback: number) => {
  const number = Number(value);
  return Number.isSafeInteger(number) && number > 0 ? number : fallback;
};

type SettingsLocationState = { settingsEntry?: string };

export const ProjectsListPage = () => {
  const { t } = useI18n();
  useUpdatePageTitle(t("projects.title"));
  const history = useHistory<SettingsLocationState>();
  const location = useLocation<SettingsLocationState>();
  const queryClient = useQueryClient();
  const api = useAPI();
  const { message } = useMzsAntApp();
  const errorMessage = useErrorMessage();
  const { isMock } = useMzsMode();
  const { has, isLoading: accessLoading } = usePermissions();
  const canView = has("projects.view");
  const canCreate = has("projects.create");
  const canChange = has("projects.change");
  const canDelete = has("projects.delete");

  const search = new URLSearchParams(location.search);
  const query = search.get("q") ?? "";
  const rawStatus = search.get("status");
  const status = rawStatus === "pending" || rawStatus === "in_progress" || rawStatus === "completed" ? rawStatus : "";
  const page = positiveInteger(search.get("page"), 1);
  const pageSize = Math.min(100, positiveInteger(search.get("page_size"), PAGE_SIZE_DEFAULT));
  const settings = readProjectSettingsQuery(location.search);
  const ownedEntry = useRef<string>();
  const settingsTrigger = useRef<HTMLElement>();

  const [deleting, setDeleting] = useState<ProjectSummary | null>(null);
  const [deleteName, setDeleteName] = useState("");
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const projectsQuery = useProjects(
    { q: query.trim() || undefined, status: status || undefined, page, page_size: pageSize },
    { enabled: canView },
  );
  const startWorkbench = useStartWorkbench();

  const updateSearch = (values: Record<string, string | undefined>) => {
    const next = new URLSearchParams(location.search);
    for (const [key, value] of Object.entries(values)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    history.replace({ ...location, search: next.toString() });
  };

  const openSettings = (projectId: number, trigger: HTMLElement) => {
    const current = history.location;
    const search = writeProjectSettingsQuery(current.search, { projectId });
    if (readProjectSettingsQuery(current.search)) {
      history.replace({ ...current, search });
      return;
    }
    const settingsEntry = crypto.randomUUID();
    settingsTrigger.current = trigger;
    ownedEntry.current = settingsEntry;
    history.push({ ...current, search, state: { ...current.state, settingsEntry } });
  };

  const closeSettings = () => {
    const current = history.location;
    if (ownedEntry.current && current.state?.settingsEntry === ownedEntry.current) history.goBack();
    else history.replace({ ...current, search: writeProjectSettingsQuery(current.search, null) });
  };

  const recordEntry = (project: ProjectSummary) => {
    startWorkbench.mutateAsync({ id: project.id }).catch(() => undefined);
  };

  const closeDelete = () => {
    setDeleting(null);
    setDeleteName("");
    setDeleteError(null);
  };

  const confirmDelete = async () => {
    if (!deleting || deleteBusy || deleteName.trim() !== deleting.title || !canDelete) return;
    setDeleteBusy(true);
    setDeleteError(null);
    try {
      const body = { project_name: deleteName.trim() };
      if (isMock) {
        await mzsRequest("DELETE", `/projects/${deleting.id}`, { body });
      } else {
        const result = await api.callApi("deleteProject", { params: { pk: deleting.id }, body, suppressError: true });
        if (!result || result.error) {
          throw new MzsApiError({
            status: result?.status ?? 0,
            code: String(result?.response?.code ?? ""),
            message: String(result?.response?.detail ?? result?.error ?? ""),
          });
        }
      }
      message.success(t("projects.deleted", { name: deleting.title }));
      closeDelete();
      if (page > 1 && projectsQuery.data?.results.length === 1)
        updateSearch({ page: page > 2 ? String(page - 1) : undefined });
      await invalidateProject(queryClient, deleting.id);
    } catch (error) {
      void invalidateProject(queryClient, deleting.id);
      setDeleteError(errorMessage(error));
    } finally {
      setDeleteBusy(false);
    }
  };

  const columns: TableColumnsType<ProjectSummary> = [
    {
      title: t("projects.column.name"),
      dataIndex: "title",
      width: 220,
      ellipsis: { showTitle: true },
      render: (title, project) => (
        <div className="flex items-center gap-2 min-w-0">
          <ProjectColorDot color={project.color} />
          <Link
            to={mzsRoutes.projectData(project.id)}
            data-external
            title={title}
            onClick={() => recordEntry(project)}
            data-testid={`mzs-project-open-${project.id}`}
          >
            {title}
          </Link>
        </div>
      ),
    },
    {
      title: t("projects.column.description"),
      dataIndex: "description",
      width: 260,
      ellipsis: { showTitle: true },
      render: (description) => description || "—",
    },
    { title: t("projects.column.total"), dataIndex: "total", width: 85, render: formatNumber },
    {
      title: t("projects.column.progress"),
      key: "progress",
      width: 160,
      render: (_, project) => <ProgressCell {...project} />,
    },
    {
      title: t("home.table.status"),
      dataIndex: "status",
      width: 105,
      render: (status: ProjectStatus) => <StatusBadge status={status} />,
    },
    {
      title: t("projects.column.creator"),
      dataIndex: "creator",
      width: 130,
      ellipsis: { showTitle: true },
      render: (creator) => creator?.display_name ?? "—",
    },
    {
      title: t("projects.column.createdAt"),
      dataIndex: "created_at",
      width: 140,
      render: (value) => formatDateTime(value),
    },
    {
      title: t("common.actions"),
      key: "actions",
      width: 235,
      fixed: "right",
      render: (_, project) => (
        <Space size={4} wrap>
          <Button
            type="link"
            size="small"
            onClick={() => {
              recordEntry(project);
              history.push(mzsRoutes.projectData(project.id));
            }}
            data-testid={`mzs-project-enter-${project.id}`}
          >
            {t("projects.enter")}
          </Button>
          {canChange && (
            <Button
              type="link"
              size="small"
              onClick={(event) => openSettings(project.id, event.currentTarget)}
              data-testid={`mzs-project-settings-${project.id}`}
            >
              {t("projects.settings")}
            </Button>
          )}
          {canDelete && (
            <Button
              type="link"
              size="small"
              danger
              onClick={() => setDeleting(project)}
              data-testid={`mzs-project-delete-${project.id}`}
            >
              {t("common.delete")}
            </Button>
          )}
        </Space>
      ),
    },
  ];

  if (accessLoading) return <LoadingState rows={6} />;
  if (!canView) return <NoPermissionState />;
  const data = projectsQuery.data;
  const create = () => history.push(mzsRoutes.projectCreate());

  return (
    <PageLayout
      data-testid="mzs-projects-page"
      title={t("projects.title")}
      actions={
        canCreate && (
          <Button type="primary" icon={<PlusOutlined />} onClick={create} data-testid="mzs-projects-create">
            {t("projects.create")}
          </Button>
        )
      }
    >
      <Card>
        <div className="flex flex-col gap-wide" data-testid="mzs-projects-table">
          <FilterBar label={t("projects.title")}>
            <Input
              allowClear
              style={{ width: 260 }}
              aria-label={t("projects.search")}
              value={query}
              placeholder={t("projects.search")}
              onChange={(event) => updateSearch({ q: event.target.value, page: undefined })}
              data-testid="mzs-projects-search"
            />
            <Select
              aria-label={t("home.table.status")}
              value={status}
              options={[
                { value: "", label: t("common.allStatus") },
                ...(["pending", "in_progress", "completed"] as const).map((value) => ({
                  value,
                  label: t(`project.status.${value}`),
                })),
              ]}
              onChange={(value) => updateSearch({ status: value, page: undefined })}
              data-testid="mzs-projects-status-filter"
              style={{ minWidth: 130 }}
            />
          </FilterBar>
          {projectsQuery.isError ? (
            <ErrorState error={projectsQuery.error} onRetry={() => projectsQuery.refetch()} />
          ) : (
            <>
              <DataTable
                rowKey="id"
                dataSource={data?.results ?? []}
                columns={columns}
                loading={projectsQuery.isFetching}
                scroll={{ x: 1335 }}
                locale={{
                  emptyText: (
                    <EmptyState
                      description={
                        <>
                          <strong>{t("projects.empty.title")}</strong>
                          <div>{t("projects.empty.description")}</div>
                        </>
                      }
                      action={canCreate && <Button onClick={create}>{t("projects.create")}</Button>}
                    />
                  ),
                }}
                pagination={
                  data
                    ? {
                        current: page,
                        pageSize,
                        total: data.count,
                        showSizeChanger: true,
                        pageSizeOptions: [10, 20, 30, 50, 100],
                        onChange: (next, size) =>
                          updateSearch({
                            page: size === pageSize && next > 1 ? String(next) : undefined,
                            page_size: size === PAGE_SIZE_DEFAULT ? undefined : String(size),
                          }),
                      }
                    : false
                }
              />
              {data && (
                <span className="text-sm text-neutral-content-subtler" data-testid="mzs-projects-total">
                  {t("common.total", { n: formatNumber(data.count) })}
                </span>
              )}
            </>
          )}
        </div>
      </Card>
      {settings && (
        <ProjectSettingsModal
          key={settings.projectId}
          projectId={settings.projectId}
          tab={settings.tab}
          onTabChange={(tab) => {
            const current = history.location;
            history.replace({
              ...current,
              search: writeProjectSettingsQuery(current.search, { projectId: settings.projectId, tab }),
            });
          }}
          onClose={closeSettings}
          returnFocus={() => settingsTrigger.current?.focus()}
        />
      )}
      <ShellOverlay
        width={460}
        open={deleting !== null}
        title={t("projects.deleteTitle")}
        onCancel={deleteBusy ? undefined : closeDelete}
        closable={!deleteBusy}
        keyboard={!deleteBusy}
        maskClosable={false}
        footer={
          <>
            <Button onClick={closeDelete} disabled={deleteBusy}>
              {t("common.cancel")}
            </Button>
            <Button
              type="primary"
              danger
              disabled={!deleting || deleteName.trim() !== deleting.title}
              loading={deleteBusy}
              onClick={confirmDelete}
              data-testid="mzs-project-delete-confirm"
            >
              {t("common.delete")}
            </Button>
          </>
        }
      >
        {deleting && (
          <div className="flex flex-col gap-base" data-testid="mzs-project-delete-dialog">
            <p>{t("projects.deleteConfirm", { name: deleting.title })}</p>
            <label>
              {t("danger.confirmLabel")}：<strong>{deleting.title}</strong>
              <Input
                value={deleteName}
                disabled={deleteBusy}
                onChange={(event) => setDeleteName(event.target.value)}
                data-testid="mzs-project-delete-name"
              />
            </label>
            {deleteName.trim() && deleteName.trim() !== deleting.title && (
              <span className="text-negative-content">{t("danger.confirmMismatch")}</span>
            )}
            {deleteError && (
              <span className="text-negative-content" role="alert" data-testid="mzs-project-delete-error">
                {deleteError}
              </span>
            )}
          </div>
        )}
      </ShellOverlay>
    </PageLayout>
  );
};
