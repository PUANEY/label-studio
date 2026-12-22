/**
 * 数据集交付中心（对照截图 08）：筛选、创建交付、详情与包/清单下载、取消 / 重试 / 删除。
 *
 * 权限：deliveries.view 看列表与详情；deliveries.create 创建；deliveries.download 下载；
 * deliveries.manage 处置（取消、重试、删除）。下载每次重新鉴权，不缓存公开链接。
 */

import { useUpdatePageTitle } from "@humansignal/core";
import { useMemo, useState } from "react";
import { useHistory, useLocation } from "react-router-dom";
import {
  Badge,
  Button,
  ConfirmDialog,
  DataTable,
  Input,
  ModalWindow,
  SearchInput,
  Select,
  Toggle,
  useToast,
  ToastType,
  type ExtendedDataTableColumnDef,
} from "@humansignal/ui";
import { ArrowClockwiseIcon } from "@phosphor-icons/react";
import {
  useCreateDelivery,
  useDeleteDelivery,
  useDeliveries,
  useDelivery,
  useDeliveryFormats,
  useJobAction,
  usePermissions,
  useProjects,
} from "../../api/hooks";
import { mzsDownload } from "../../api";
import { PageLayout } from "../../components/PageLayout";
import { ErrorState, LoadingState, NoPermissionState, useErrorMessage } from "../../components/StateViews";
import { formatBytes, formatDateTime, useI18n, type I18nKey } from "../../i18n";
import type { Delivery, JobState } from "../../types";
import { RowAction, TableFooter } from "../System/shared";
import styles from "./DeliveryCenterPage.module.css";

const PAGE_SIZE_DEFAULT = 20;
const DELIVERY_ID_PARAM = "delivery_id";
const DELIVERY_ID_PATTERN = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;

const STATES: JobState[] = ["queued", "running", "paused", "succeeded", "partial_failed", "failed", "canceled"];

/** 契约首发支持的导出格式（用于列表筛选；项目实际可用范围以能力接口为准）。 */
const ALL_FORMATS = ["JSON", "CSV", "YOLO", "YOLO_WITH_IMAGES", "ASR_MANIFEST"];

const STATUS_LABEL: Record<JobState, I18nKey> = {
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

const stateVariant = (status: JobState) => {
  if (status === "succeeded") return "positive" as const;
  if (status === "failed" || status === "partial_failed") return "negative" as const;
  if (status === "running" || status === "queued") return "primary" as const;
  if (status === "paused" || status === "pausing" || status === "canceling") return "warning" as const;
  return "neutral" as const;
};

export const DeliveryCenterPage = () => {
  const { t } = useI18n();
  useUpdatePageTitle(t("deliveries.title"));
  const toast = useToast();
  const errorMessage = useErrorMessage();
  const { has, isLoading: accessLoading } = usePermissions();
  const history = useHistory();
  const location = useLocation();
  const requestedId = new URLSearchParams(location.search).get(DELIVERY_ID_PARAM);
  const deliveryId = requestedId && DELIVERY_ID_PATTERN.test(requestedId) ? requestedId.toLowerCase() : undefined;

  const canView = has("deliveries.view");
  const canCreate = has("deliveries.create");
  const canDownload = has("deliveries.download");
  const canManage = has("deliveries.manage");

  const [query, setQuery] = useState("");
  const [projectFilter, setProjectFilter] = useState<number | "">("");
  const [formatFilter, setFormatFilter] = useState<string>("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(PAGE_SIZE_DEFAULT);

  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [projectId, setProjectId] = useState<number | "">("");
  const [format, setFormat] = useState<string>("");
  const [scope, setScope] = useState<"all" | "selected">("all");
  const [taskIds, setTaskIds] = useState("");
  const [includeMedia, setIncludeMedia] = useState<boolean | undefined>(undefined);

  const [deleting, setDeleting] = useState<Delivery | null>(null);

  const selectDelivery = (id?: string) => {
    const search = new URLSearchParams(location.search);
    if (id) search.set(DELIVERY_ID_PARAM, id);
    else search.delete(DELIVERY_ID_PARAM);
    const nextLocation = { ...location, search: search.toString() };
    if (id) history.push(nextLocation);
    else history.replace(nextLocation);
  };

  const params = useMemo(
    () => ({
      q: query.trim() || undefined,
      project_id: projectFilter === "" ? undefined : projectFilter,
      format: formatFilter === "" ? undefined : formatFilter,
      status: statusFilter === "" ? undefined : (statusFilter as JobState),
      page,
      page_size: pageSize,
    }),
    [query, projectFilter, formatFilter, statusFilter, page, pageSize],
  );

  const deliveriesQuery = useDeliveries(params, { enabled: canView });
  const detailQuery = useDelivery(deliveryId, { enabled: canView && !accessLoading });
  const detail = detailQuery.isSuccess ? detailQuery.data : undefined;
  const projectsQuery = useProjects({ page_size: 100 }, { enabled: canView });
  const formatsQuery = useDeliveryFormats(typeof projectId === "number" ? projectId : undefined, {
    enabled: canCreate && typeof projectId === "number",
  });
  const createDelivery = useCreateDelivery();
  const deleteDelivery = useDeleteDelivery();
  const jobAction = useJobAction();

  const projects = projectsQuery.data?.results ?? [];
  const deliveries = deliveriesQuery.data?.results ?? [];
  const formats = formatsQuery.data?.formats ?? [];

  const projectName = (id: number) => projects.find((project) => project.id === id)?.title ?? String(id);

  const openCreate = () => {
    setFormError(null);
    setName("");
    setProjectId("");
    setFormat("");
    setScope("all");
    setTaskIds("");
    setIncludeMedia(undefined);
    setCreating(true);
  };

  const submitCreate = async () => {
    setFormError(null);
    if (typeof projectId !== "number") {
      setFormError(t("deliveries.field.project"));
      return;
    }
    const ids = taskIds
      .split(/[,\s]+/)
      .map((value) => Number(value))
      .filter((value) => Number.isFinite(value) && value > 0);

    try {
      const result = await createDelivery.mutateAsync({
        project_id: projectId,
        name: name.trim(),
        format,
        scope: scope === "selected" ? { type: "selected", task_ids: ids } : { type: "all" },
        ...(includeMedia === undefined ? {} : { include_media: includeMedia }),
      });
      toast?.show({
        message: t("deliveries.created", { number: result.delivery.number }),
        type: ToastType.info,
      });
      setCreating(false);
    } catch (error) {
      setFormError(errorMessage(error));
    }
  };

  const confirmDelete = async () => {
    if (!deleting) return;
    const target = deleting;
    setDeleting(null);
    try {
      await deleteDelivery.mutateAsync(target.id);
      toast?.show({ message: t("deliveries.deleted", { number: target.number }), type: ToastType.info });
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  const actJob = async (delivery: Delivery, action: "cancel" | "retry") => {
    try {
      await jobAction.mutateAsync({ id: delivery.job_id, action });
      toast?.show({
        message: action === "cancel" ? t("deliveries.cancelled") : t("deliveries.retried"),
        type: ToastType.info,
      });
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  const download = async (delivery: Delivery, kind: "package" | "manifest") => {
    const meta = kind === "package" ? delivery.package : delivery.manifest;
    if (!meta) return;
    try {
      const { blob, filename } = await mzsDownload(meta.download_path);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename ?? meta.filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
      toast?.show({
        message: t("deliveries.downloadStarted", { filename: filename ?? meta.filename }),
        type: ToastType.info,
      });
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  const columns = useMemo<ExtendedDataTableColumnDef<Delivery>[]>(
    () => [
      {
        id: "number",
        header: t("deliveries.column.number"),
        size: 95,
        cell: ({ row }) => <span className="text-primary-content">{row.original.number}</span>,
      },
      {
        id: "name",
        header: t("deliveries.column.name"),
        size: 128,
        cell: ({ row }) => <span className="truncate block">{row.original.name}</span>,
      },
      {
        id: "project",
        header: t("deliveries.column.project"),
        size: 128,
        cell: ({ row }) => (
          <span className="truncate block text-primary-content">{projectName(row.original.project_id)}</span>
        ),
      },
      {
        id: "format",
        header: t("deliveries.column.format"),
        size: 96,
        cell: ({ row }) => (
          <Badge variant="neutral" look="ghost">
            {row.original.format}
          </Badge>
        ),
      },
      {
        id: "count",
        header: t("deliveries.column.count"),
        size: 68,
        cell: ({ row }) => <span className="tabular-nums">{row.original.task_count}</span>,
      },
      {
        id: "size",
        header: t("deliveries.column.size"),
        size: 78,
        cell: ({ row }) => (
          <span className="tabular-nums">
            {row.original.package ? formatBytes(row.original.package.size_bytes) : "—"}
          </span>
        ),
      },
      {
        id: "status",
        header: t("deliveries.column.status"),
        size: 84,
        cell: ({ row }) => (
          <div className="flex flex-col gap-tightest">
            <Badge variant={stateVariant(row.original.status)}>{t(STATUS_LABEL[row.original.status])}</Badge>
            {row.original.snapshot_status === "expired" && (
              <span className="text-xs text-warning-content">{t("deliveries.snapshotExpiredHint")}</span>
            )}
          </div>
        ),
      },
      {
        id: "created_at",
        header: t("deliveries.column.createdAt"),
        size: 136,
        cell: ({ row }) => (
          <span className="text-neutral-content-subtle">{formatDateTime(row.original.created_at)}</span>
        ),
      },
      {
        id: "actions",
        header: t("common.actions"),
        size: 138,
        cell: ({ row }) => (
          <div className="flex flex-wrap items-center gap-tightest">
            <RowAction
              onClick={() => selectDelivery(row.original.id)}
              testId={`mzs-delivery-detail-${row.original.number}`}
            >
              {t("deliveries.detail")}
            </RowAction>
            {canDownload && row.original.package && (
              <RowAction
                onClick={() => download(row.original, "package")}
                testId={`mzs-delivery-download-${row.original.number}`}
              >
                {t("deliveries.download")}
              </RowAction>
            )}
            {canDownload && row.original.manifest && (
              <RowAction
                onClick={() => download(row.original, "manifest")}
                testId={`mzs-delivery-manifest-${row.original.number}`}
              >
                {t("deliveries.manifest")}
              </RowAction>
            )}
            {canManage && ["queued", "running"].includes(row.original.status) && (
              <RowAction
                onClick={() => actJob(row.original, "cancel")}
                testId={`mzs-delivery-cancel-${row.original.number}`}
              >
                {t("deliveries.cancel")}
              </RowAction>
            )}
            {canManage && ["failed", "partial_failed", "canceled"].includes(row.original.status) && (
              <RowAction
                onClick={() => actJob(row.original, "retry")}
                testId={`mzs-delivery-retry-${row.original.number}`}
              >
                {t("deliveries.retry")}
              </RowAction>
            )}
            {canManage && (
              <RowAction
                danger
                onClick={() => setDeleting(row.original)}
                testId={`mzs-delivery-delete-${row.original.number}`}
              >
                {t("common.delete")}
              </RowAction>
            )}
          </div>
        ),
      },
    ],
    [t, canDownload, canManage, projectName, download, actJob, selectDelivery],
  );

  if (accessLoading) return <LoadingState rows={6} />;
  if (!canView) return <NoPermissionState />;

  const data = deliveriesQuery.data;

  return (
    <PageLayout
      title={t("deliveries.title")}
      description={t("deliveries.description")}
      actions={
        canCreate ? (
          <Button onClick={openCreate} data-testid="mzs-delivery-create">
            {t("deliveries.create")}
          </Button>
        ) : undefined
      }
      filters={
        <>
          <SearchInput
            size="small"
            value={query}
            placeholder={t("deliveries.search")}
            onChange={(event) => {
              setQuery(event.target.value);
              setPage(1);
            }}
            data-testid="mzs-delivery-search"
          />
          <Select
            size="small"
            value={projectFilter}
            options={[
              { value: "" as const, label: t("deliveries.filter.project") },
              ...projects.map((project) => ({ value: project.id, label: project.title })),
            ]}
            onChange={(value: number | "") => {
              setProjectFilter(value);
              setPage(1);
            }}
            dataTestid="mzs-delivery-project-filter"
            aria-label={t("deliveries.column.project")}
          />
          <Select
            size="small"
            value={formatFilter}
            options={[
              { value: "", label: t("deliveries.filter.format") },
              ...ALL_FORMATS.map((value) => ({ value, label: value })),
            ]}
            onChange={(value: string) => {
              setFormatFilter(value);
              setPage(1);
            }}
            dataTestid="mzs-delivery-format-filter"
            aria-label={t("deliveries.column.format")}
          />
          <Select
            size="small"
            value={statusFilter}
            options={[
              { value: "", label: t("deliveries.filter.status") },
              ...STATES.map((value) => ({ value, label: t(STATUS_LABEL[value]) })),
            ]}
            onChange={(value: string) => {
              setStatusFilter(value);
              setPage(1);
            }}
            dataTestid="mzs-delivery-status-filter"
            aria-label={t("common.status")}
          />
          <Button
            look="ghost"
            variant="neutral"
            size="small"
            leading={<ArrowClockwiseIcon className="w-4 h-4" />}
            onClick={() => deliveriesQuery.refetch()}
            aria-label={t("jobs.refresh")}
            data-testid="mzs-delivery-refresh"
          />
        </>
      }
      footer={
        data ? (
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
        ) : undefined
      }
    >
      {deliveriesQuery.isLoading ? (
        <LoadingState rows={5} />
      ) : deliveriesQuery.isError ? (
        <ErrorState error={deliveriesQuery.error} onRetry={() => deliveriesQuery.refetch()} />
      ) : (
        <DataTable
          data={deliveries}
          columns={columns}
          enableSorting={false}
          className={styles.table}
          bodyCellClassName={styles.cell}
          getRowId={(row) => row.id}
          emptyState={{ title: t("state.empty.title"), description: t("state.empty.description") }}
          dataTestId="mzs-deliveries-table"
        />
      )}

      <ModalWindow
        open={creating}
        onOpenChange={(open) => {
          if (!open) setCreating(false);
        }}
        title={t("deliveries.createTitle")}
        size="small"
        dataTestId="mzs-delivery-modal"
        footer={
          <div className="flex justify-end gap-tight">
            <Button look="outlined" variant="neutral" onClick={() => setCreating(false)}>
              {t("common.cancel")}
            </Button>
            <Button onClick={submitCreate} waiting={createDelivery.isPending} data-testid="mzs-delivery-save">
              {t("common.create")}
            </Button>
          </div>
        }
      >
        <div className="flex flex-col gap-wide">
          <label className="flex flex-col gap-tightest text-sm">
            <span>
              {t("deliveries.field.project")} <span className="text-negative-content">*</span>
            </span>
            <Select
              value={projectId}
              options={[
                { value: "" as const, label: t("deliveries.filter.project") },
                ...projects.map((project) => ({ value: project.id, label: project.title })),
              ]}
              onChange={(value: number | "") => {
                setProjectId(value);
                setFormat("");
                setIncludeMedia(undefined);
              }}
              dataTestid="mzs-delivery-project"
              aria-label={t("deliveries.field.project")}
            />
          </label>

          <label className="flex flex-col gap-tightest text-sm">
            <span>
              {t("deliveries.field.name")} <span className="text-negative-content">*</span>
            </span>
            <Input value={name} onChange={(event) => setName(event.target.value)} data-testid="mzs-delivery-name" />
          </label>

          <label className="flex flex-col gap-tightest text-sm">
            <span>
              {t("deliveries.field.format")} <span className="text-negative-content">*</span>
            </span>
            <Select
              value={format}
              options={[
                { value: "" as const, label: t("deliveries.filter.format") },
                ...formats.map((item) => ({
                  value: item.key,
                  label: item.enabled ? item.key : t("deliveries.formatUnavailable", { reason: item.reason ?? "" }),
                })),
              ]}
              onChange={(value: string) => {
                setFormat(value);
                const selected = formats.find((item) => item.key === value);
                setIncludeMedia(selected ? selected.includes_media : undefined);
              }}
              dataTestid="mzs-delivery-format"
              aria-label={t("deliveries.field.format")}
            />
            {formats.find((item) => item.key === format && !item.enabled) && (
              <span className="text-xs text-negative-content">
                {t("deliveries.formatUnavailable", {
                  reason: formats.find((item) => item.key === format)?.reason ?? "",
                })}
              </span>
            )}
          </label>

          <label className="flex flex-col gap-tightest text-sm">
            <span>{t("deliveries.field.scope")}</span>
            <Select
              value={scope}
              options={[
                { value: "all" as const, label: t("deliveries.scope.all") },
                { value: "selected" as const, label: t("deliveries.scope.selected") },
              ]}
              onChange={(value: "all" | "selected") => setScope(value)}
              dataTestid="mzs-delivery-scope"
              aria-label={t("deliveries.field.scope")}
            />
          </label>

          {scope === "selected" && (
            <label className="flex flex-col gap-tightest text-sm">
              <span>{t("deliveries.field.taskIds")}</span>
              <Input
                value={taskIds}
                placeholder="1001, 1002"
                onChange={(event) => setTaskIds(event.target.value)}
                data-testid="mzs-delivery-task-ids"
              />
            </label>
          )}

          <div className="flex flex-col gap-tightest">
            <Toggle
              checked={includeMedia ?? false}
              onChange={(event) => setIncludeMedia(event.target.checked)}
              label={t("deliveries.field.includeMedia")}
              data-testid="mzs-delivery-include-media"
            />
            <span className="text-xs text-neutral-content-subtler">{t("deliveries.includeMediaHint")}</span>
          </div>

          {formError && (
            <p className="text-sm text-negative-content" role="alert" data-testid="mzs-delivery-form-error">
              {formError}
            </p>
          )}
        </div>
      </ModalWindow>

      <ModalWindow
        open={!!deliveryId}
        onOpenChange={(open) => {
          if (!open) selectDelivery();
        }}
        title={t("deliveries.detailTitle")}
        size="small"
        dataTestId="mzs-delivery-detail-modal"
        footer={
          <div className="flex justify-end gap-tight">
            <Button
              look="outlined"
              variant="neutral"
              onClick={() => selectDelivery()}
              data-testid="mzs-delivery-detail-close"
            >
              {t("common.close")}
            </Button>
          </div>
        }
      >
        {deliveryId && detailQuery.isLoading && <LoadingState rows={3} />}
        {detailQuery.isError && <ErrorState error={detailQuery.error} onRetry={() => detailQuery.refetch()} />}
        {detail && (
          <dl className="flex flex-col gap-tight text-sm">
            <div className="flex justify-between gap-tight">
              <dt className="text-neutral-content-subtle">{t("deliveries.column.number")}</dt>
              <dd>{detail.number}</dd>
            </div>
            <div className="flex justify-between gap-tight">
              <dt className="text-neutral-content-subtle">{t("deliveries.column.name")}</dt>
              <dd className="truncate">{detail.name}</dd>
            </div>
            <div className="flex justify-between gap-tight">
              <dt className="text-neutral-content-subtle">{t("deliveries.column.project")}</dt>
              <dd>{projectName(detail.project_id)}</dd>
            </div>
            <div className="flex justify-between gap-tight">
              <dt className="text-neutral-content-subtle">{t("deliveries.detail.format")}</dt>
              <dd>{detail.format}</dd>
            </div>
            <div className="flex justify-between gap-tight">
              <dt className="text-neutral-content-subtle">{t("deliveries.detail.count")}</dt>
              <dd>{detail.task_count}</dd>
            </div>
            <div className="flex justify-between gap-tight">
              <dt className="text-neutral-content-subtle">{t("deliveries.detail.snapshot")}</dt>
              <dd data-testid="mzs-delivery-snapshot">{t(`deliveries.snapshot.${detail.snapshot_status}`)}</dd>
            </div>
            {detail.captured_at && (
              <div className="flex justify-between gap-tight">
                <dt className="text-neutral-content-subtle">{t("deliveries.detail.capturedAt")}</dt>
                <dd>{formatDateTime(detail.captured_at)}</dd>
              </div>
            )}
            <div className="flex justify-between gap-tight">
              <dt className="text-neutral-content-subtle">{t("deliveries.detail.job")}</dt>
              <dd>{detail.job_id}</dd>
            </div>

            <div className="flex flex-col gap-tightest pt-tight">
              <span className="text-neutral-content-subtle">{t("deliveries.detail.package")}</span>
              {detail.package ? (
                <div className="flex flex-col gap-tightest">
                  <span>
                    {t("deliveries.detail.size")}: {formatBytes(detail.package.size_bytes)}
                  </span>
                  <span className="break-all text-xs">
                    {t("deliveries.detail.sha256")}: {detail.package.checksum.value}
                  </span>
                  {canDownload && (
                    <Button
                      look="outlined"
                      size="small"
                      onClick={() => download(detail, "package")}
                      data-testid="mzs-delivery-detail-package"
                    >
                      {t("deliveries.download")}
                    </Button>
                  )}
                </div>
              ) : (
                <span className="text-neutral-content-subtler">—</span>
              )}
            </div>

            <div className="flex flex-col gap-tightest">
              <span className="text-neutral-content-subtle">{t("deliveries.detail.manifest")}</span>
              {detail.manifest ? (
                <div className="flex flex-col gap-tightest">
                  <span>
                    {t("deliveries.detail.size")}: {formatBytes(detail.manifest.size_bytes)}
                  </span>
                  <span className="break-all text-xs">
                    {t("deliveries.detail.sha256")}: {detail.manifest.checksum.value}
                  </span>
                  {canDownload && (
                    <Button
                      look="outlined"
                      size="small"
                      onClick={() => download(detail, "manifest")}
                      data-testid="mzs-delivery-detail-manifest"
                    >
                      {t("deliveries.manifest")}
                    </Button>
                  )}
                </div>
              ) : (
                <span className="text-neutral-content-subtler">—</span>
              )}
            </div>

            {detail.snapshot_status === "expired" && (
              <p className="text-sm text-warning-content">{t("deliveries.snapshotExpiredHint")}</p>
            )}
          </dl>
        )}
      </ModalWindow>

      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(open) => {
          if (!open) setDeleting(null);
        }}
        title={t("deliveries.deleteTitle")}
        okText={t("common.delete")}
        cancelText={t("common.cancel")}
        buttonLook="negative"
        onOk={confirmDelete}
        dataTestId="mzs-delivery-delete-dialog"
      >
        {deleting ? t("deliveries.deleteConfirm", { name: deleting.name }) : ""}
      </ConfirmDialog>
    </PageLayout>
  );
};
