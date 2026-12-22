import { useUpdatePageTitle } from "@humansignal/core";
import { ArrowClockwiseIcon } from "@phosphor-icons/react";
import { Alert, Button, Input, Select, Space, type TableColumnsType } from "antd5";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useHistory, useLocation } from "react-router";
import { mzsRequest } from "../../api";
import { useAccess, useDeliveries, usePermissions, useProjects } from "../../api/hooks";
import { useErrorMessage } from "../../components/StateViews";
import { formatBytes, formatDateTime, useI18n } from "../../i18n";
import type { Delivery, JobState } from "../../types";
import { DangerConfirm, DataTable, EmptyState, FilterBar, PageHeader, StatusTag } from "../../ui";
import layout from "../../ui/layout.module.css";
import styles from "./DeliveryCenterPage.module.css";
import { DeliveryCreateModal } from "./DeliveryCreateModal";
import { DeliveryDetail } from "./DeliveryDetail";
import { type DeliveryLocationState, deliveryIdFromSearch, deliverySearch, isTaskListLocation } from "./deliveryFlow";
import { activeDelivery, deliveryStatusTone, DownloadLink, STATE_LABEL } from "./deliveryStatus";

const FORMATS = ["JSON", "CSV", "YOLO", "YOLO_WITH_IMAGES", "ASR_MANIFEST"];
const DEFAULT_PAGE_SIZE = 20;

function positiveInt(value: string | null, fallback: number) {
  const number = Number(value);
  return Number.isSafeInteger(number) && number > 0 ? number : fallback;
}

export function DeliveryCenterPage() {
  const { t, isZh } = useI18n();
  useUpdatePageTitle(t("deliveries.title"));
  const errorMessage = useErrorMessage();
  const history = useHistory<DeliveryLocationState>();
  const location = useLocation<DeliveryLocationState>();
  const { has, isLoading, isError } = usePermissions();
  const { error: accessError } = useAccess();
  const canView = has("deliveries.view") && !isError;
  const canCreate = has("deliveries.create") && has("projects.view") && !isError;
  const canDownload = has("deliveries.download") && !isError;
  const canManage = has("deliveries.manage") && !isError;
  const [creating, setCreating] = useState(false);
  const [deleting, setDeleting] = useState<Delivery>();
  const [notice, setNotice] = useState<{ type: "success" | "error" | "info"; message: string }>();
  const queryClient = useQueryClient();
  const deleteAttempt = useRef<{ id: string; key: string }>();
  const deletion = useMutation({
    mutationFn: ({ id, key }: { id: string; key: string }) =>
      mzsRequest("DELETE", `/deliveries/${encodeURIComponent(id)}`, { idempotencyKey: key }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["mzs", "deliveries"] });
      queryClient.invalidateQueries({ queryKey: ["mzs", "jobs"] });
    },
  });
  const detailId = deliveryIdFromSearch(location.search);
  const query = new URLSearchParams(location.search);
  const state = query.get("status");
  const scope = {
    q: query.get("q")?.trim() || undefined,
    project_id: positiveInt(query.get("project"), 0) || undefined,
    format: FORMATS.find((item) => item === query.get("format")),
    status: state && Object.hasOwn(STATE_LABEL, state) ? (state as JobState) : undefined,
    page: positiveInt(query.get("page"), 1),
    page_size: Math.min(100, positiveInt(query.get("pageSize"), DEFAULT_PAGE_SIZE)),
  };
  const deliveries = useDeliveries(scope, { enabled: canView });
  const projects = useProjects({ page_size: 100 }, { enabled: canView });
  const projectRows = projects.data?.results ?? [];
  const projectLabel = (id: number) => projectRows.find((project) => project.id === id)?.title ?? String(id);

  const updateList = (changes: Record<string, string | number | undefined>) => {
    for (const [name, value] of Object.entries(changes)) {
      if (value) query.set(name, String(value));
      else query.delete(name);
    }
    const search = query.toString();
    history.replace({ ...location, search: search ? `?${search}` : "" });
  };
  const openDetail = (id: string) =>
    history.push({
      pathname: location.pathname,
      search: deliverySearch(location.search, id),
      state: { deliveryOpenedHere: true },
    });
  const taskList = location.state?.taskList;
  const fromTasks = !!taskList && isTaskListLocation(taskList);
  const closeDetail = () => {
    if (location.state?.deliveryOpenedHere) history.goBack();
    else if (fromTasks) history.goBack();
    else history.replace({ ...location, search: deliverySearch(location.search) });
  };

  const confirmDelete = async () => {
    if (!deleting || deletion.isLoading) return;
    if (deleteAttempt.current?.id !== deleting.id) {
      deleteAttempt.current = { id: deleting.id, key: crypto.randomUUID() };
    }
    try {
      await deletion.mutateAsync(deleteAttempt.current);
      deleteAttempt.current = undefined;
      if (detailId === deleting.id) closeDetail();
      setNotice({ type: "success", message: t("deliveries.deleted", { number: deleting.number }) });
      setDeleting(undefined);
    } catch (error) {
      setNotice({ type: "error", message: errorMessage(error) });
    }
  };

  const columns: TableColumnsType<Delivery> = [
    { title: t("deliveries.column.number"), dataIndex: "number", width: 170, ellipsis: true },
    { title: t("deliveries.column.name"), dataIndex: "name", ellipsis: true },
    {
      title: t("deliveries.column.project"),
      width: 150,
      ellipsis: true,
      render: (_, item) => projectLabel(item.project_id),
    },
    {
      title: t("deliveries.column.format"),
      dataIndex: "format",
      width: 150,
      render: (value) => <StatusTag>{value}</StatusTag>,
    },
    { title: t("deliveries.column.count"), dataIndex: "task_count", width: 78, align: "right" },
    {
      title: t("deliveries.column.size"),
      width: 100,
      align: "right",
      render: (_, item) => (item.package ? formatBytes(item.package.size_bytes) : "—"),
    },
    {
      title: t("deliveries.column.status"),
      width: 104,
      render: (_, item) => <StatusTag tone={deliveryStatusTone(item.status)}>{t(STATE_LABEL[item.status])}</StatusTag>,
    },
    { title: t("deliveries.column.createdAt"), dataIndex: "created_at", width: 145, render: formatDateTime },
    {
      title: t("common.actions"),
      key: "actions",
      width: 186,
      render: (_, item) => (
        <Space size={0} wrap>
          <Button
            type="link"
            size="small"
            onClick={() => openDetail(item.id)}
            data-testid={`mzs-delivery-detail-${item.number}`}
          >
            {t("deliveries.detail")}
          </Button>
          {canDownload && item.status === "succeeded" && (
            <DownloadLink delivery={item} kind="package" testId={`mzs-delivery-download-${item.number}`} />
          )}
          {canManage && !activeDelivery(item.status) && (
            <Button
              type="link"
              danger
              size="small"
              onClick={() => setDeleting(item)}
              data-testid={`mzs-delivery-delete-${item.number}`}
            >
              {t("common.delete")}
            </Button>
          )}
        </Space>
      ),
    },
  ];

  if (isLoading) return <DataTable loading rowKey="id" />;
  if (!canView)
    return (
      <div data-testid="mzs-no-permission">
        <EmptyState description={isError && accessError ? errorMessage(accessError) : t("state.forbidden.title")} />
      </div>
    );

  return (
    <main className={layout.pageStack}>
      <PageHeader
        title={t("deliveries.title")}
        description={t("deliveries.description")}
        actions={
          canCreate && (
            <Button type="primary" onClick={() => setCreating(true)} data-testid="mzs-delivery-create">
              {t("deliveries.create")}
            </Button>
          )
        }
      />
      <FilterBar
        label={t("deliveries.search")}
        actions={
          <Button
            icon={<ArrowClockwiseIcon />}
            aria-label={t("jobs.refresh")}
            onClick={() => deliveries.refetch()}
            loading={deliveries.isFetching}
            data-testid="mzs-delivery-refresh"
          />
        }
      >
        <Input
          className={styles.search}
          value={query.get("q") ?? ""}
          maxLength={255}
          allowClear
          placeholder={t("deliveries.search")}
          aria-label={t("deliveries.search")}
          onChange={(e) => updateList({ q: e.target.value, page: undefined })}
          data-testid="mzs-delivery-search"
        />
        <Select
          className={styles.filter}
          value={scope.project_id}
          allowClear
          placeholder={t("deliveries.filter.project")}
          aria-label={t("deliveries.column.project")}
          options={projectRows.map(({ id, title }) => ({ value: id, label: title }))}
          onChange={(project) => updateList({ project, page: undefined })}
          data-testid="mzs-delivery-project-filter"
        />
        <Select
          className={styles.filter}
          value={scope.format}
          allowClear
          placeholder={t("deliveries.filter.format")}
          aria-label={t("deliveries.column.format")}
          options={FORMATS.map((format) => ({ value: format, label: format }))}
          onChange={(format) => updateList({ format, page: undefined })}
          data-testid="mzs-delivery-format-filter"
        />
        <Select
          className={styles.filter}
          value={scope.status}
          allowClear
          placeholder={t("deliveries.filter.status")}
          aria-label={t("common.status")}
          options={Object.entries(STATE_LABEL).map(([value, label]) => ({ value, label: t(label) }))}
          onChange={(status) => updateList({ status, page: undefined })}
          data-testid="mzs-delivery-status-filter"
        />
      </FilterBar>
      {notice && (
        <Alert type={notice.type} message={notice.message} showIcon closable onClose={() => setNotice(undefined)} />
      )}
      {deliveries.isError ? (
        <Alert
          type="error"
          showIcon
          message={errorMessage(deliveries.error)}
          action={<Button onClick={() => deliveries.refetch()}>{t("common.retry")}</Button>}
        />
      ) : (
        <div data-testid={deliveries.isLoading ? undefined : "mzs-deliveries-table"}>
          <DataTable
            columns={columns}
            dataSource={deliveries.data?.results ?? []}
            loading={deliveries.isLoading}
            rowKey="id"
            scroll={{ x: 1120 }}
            locale={{ emptyText: <EmptyState description={t("state.empty.title")} /> }}
            pagination={{
              current: scope.page,
              pageSize: scope.page_size,
              total: deliveries.data?.count,
              showSizeChanger: true,
              onChange: (page, pageSize) => updateList({ page: pageSize === scope.page_size ? page : 1, pageSize }),
            }}
          />
        </div>
      )}
      {canCreate && creating && (
        <DeliveryCreateModal
          projects={projectRows}
          onClose={() => setCreating(false)}
          onCreated={({ delivery }) => {
            setCreating(false);
            setNotice({ type: "info", message: t("deliveries.created", { number: delivery.number }) });
            openDetail(delivery.id);
          }}
        />
      )}
      {detailId && (
        <DeliveryDetail
          key={detailId}
          id={detailId}
          canDownload={canDownload}
          canManage={canManage}
          projectLabel={projectLabel}
          onClose={closeDetail}
          onDelete={setDeleting}
          onUpdate={() => deliveries.refetch()}
          returnLabel={fromTasks ? (isZh ? "返回任务列表" : "Back to task list") : undefined}
        />
      )}
      <DangerConfirm
        open={!!deleting && canManage}
        loading={deletion.isLoading}
        title={t("deliveries.deleteTitle")}
        confirmText={t("common.delete")}
        cancelText={t("common.cancel")}
        onConfirm={confirmDelete}
        onCancel={() => setDeleting(undefined)}
      >
        {deleting && t("deliveries.deleteConfirm", { name: deleting.name })}
        {deletion.isError && notice?.type === "error" && <Alert type="error" message={notice.message} />}
      </DangerConfirm>
    </main>
  );
}
