/**
 * 模型仓库（对照截图 04）：模型列表、接入与编辑、连通测试、兼容性检查、项目绑定/解绑。
 *
 * 权限：models.view 看列表；models.manage 接入/编辑/删除/连通测试；models.bind 绑定项目。
 * 端点地址与凭证引用按契约只在 models.manage 时下发（没有就显示占位，不前端猜）。
 */

import { useEffect, useMemo, useRef, useState } from "react";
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
import { ArrowsClockwiseIcon, LinkIcon } from "@phosphor-icons/react";
import {
  useCheckCompatibility,
  useCreateModel,
  useDeleteModel,
  useModelCheck,
  useModels,
  usePermissions,
  useProjectModelBinding,
  useProjects,
  useStartModelCheck,
  useUpdateModel,
  useUpdateModelBinding,
} from "../../api/hooks";
import { PageLayout } from "../../components/PageLayout";
import { ErrorState, LoadingState, NoPermissionState, useErrorMessage } from "../../components/StateViews";
import { formatDateTime, useI18n, type I18nKey } from "../../i18n";
import type { Compatibility, ModelEndpoint, ModelStatus } from "../../types";
import { RowAction, TableFooter } from "../System/shared";

const PAGE_SIZE_DEFAULT = 20;

const ADAPTERS = ["native_v1", "ls_ml"] as const;
const STATUSES: ModelStatus[] = ["healthy", "unhealthy", "stale", "unknown", "disabled"];

type TaskLabelKey =
  | "models.task.detection"
  | "models.task.segmentation"
  | "models.task.classification"
  | "models.task.text"
  | "models.task.generic";

/** 控件类型 → 任务类型展示名。 */
const TASK_LABEL: Record<string, TaskLabelKey> = {
  RectangleLabels: "models.task.detection",
  BoundingBoxLabels: "models.task.detection",
  PolygonLabels: "models.task.segmentation",
  Choices: "models.task.classification",
  TextArea: "models.task.text",
};

interface ModelFormState {
  id: number | null;
  name: string;
  endpoint: string;
  adapter: "native_v1" | "ls_ml";
  modelKey: string;
  credentialRef: string;
  enabled: boolean;
  version: number;
}

const emptyForm = (): ModelFormState => ({
  id: null,
  name: "",
  endpoint: "",
  adapter: "native_v1",
  modelKey: "",
  credentialRef: "",
  enabled: true,
  version: 1,
});

export const ModelRegistryPage = () => {
  const { t } = useI18n();
  const toast = useToast();
  const errorMessage = useErrorMessage();
  const { has, isLoading: accessLoading } = usePermissions();

  const canView = has("models.view");
  const canManage = has("models.manage");
  const canBind = has("models.bind");

  const [query, setQuery] = useState("");
  const [adapter, setAdapter] = useState<string>("");
  const [status, setStatus] = useState<string>("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(PAGE_SIZE_DEFAULT);

  const [form, setForm] = useState<ModelFormState | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<ModelEndpoint | null>(null);

  const [bindModel, setBindModel] = useState<ModelEndpoint | null>(null);
  const [bindProjectId, setBindProjectId] = useState<number | "">("");
  const [labelMapText, setLabelMapText] = useState("");
  const [compatibility, setCompatibility] = useState<Compatibility | null>(null);
  const [unbinding, setUnbinding] = useState(false);

  const [pendingCheck, setPendingCheck] = useState<{ modelId: number; checkId: string } | null>(null);
  const reportedChecks = useRef(new Set<string>());

  const params = useMemo(
    () => ({
      q: query.trim() || undefined,
      adapter: adapter === "" ? undefined : (adapter as "native_v1" | "ls_ml"),
      status: status === "" ? undefined : (status as ModelStatus),
      page,
      page_size: pageSize,
    }),
    [query, adapter, status, page, pageSize],
  );

  const modelsQuery = useModels(params, { enabled: canView });
  const projectsQuery = useProjects({ page_size: 100 }, { enabled: canView });
  const createModel = useCreateModel();
  const updateModel = useUpdateModel();
  const deleteModel = useDeleteModel();
  const startCheck = useStartModelCheck();
  const checkCompatibility = useCheckCompatibility();
  const updateBinding = useUpdateModelBinding();

  const bindingQuery = useProjectModelBinding(typeof bindProjectId === "number" ? bindProjectId : undefined, {
    enabled: canView && bindModel !== null,
  });

  const checkReport = useModelCheck(pendingCheck?.modelId, pendingCheck?.checkId, { enabled: !!pendingCheck });

  // 连通测试结束后刷新列表（健康状态、耗时、版本），每个 check_id 只提示一次。
  useEffect(() => {
    const report = checkReport.data;
    if (!report || !pendingCheck) return;
    if (report.status !== "succeeded" && report.status !== "failed") return;
    if (reportedChecks.current.has(report.check_id)) return;
    reportedChecks.current.add(report.check_id);

    void modelsQuery.refetch();
    const model = modelsQuery.data?.results.find((item) => item.id === pendingCheck.modelId);
    toast?.show({
      message:
        report.status === "succeeded"
          ? t("models.checkPassed", { n: model?.latency_ms ?? 0 })
          : t("models.checkFailed"),
      type: report.status === "succeeded" ? ToastType.info : ToastType.error,
    });
  }, [checkReport.data, pendingCheck, modelsQuery.data, t, toast]);

  const projects = projectsQuery.data?.results ?? [];
  const models = modelsQuery.data?.results ?? [];
  const projectName = (id: number) => projects.find((project) => project.id === id)?.title ?? String(id);

  const healthVariant = (model: ModelEndpoint) => {
    if (!model.enabled) return "neutral" as const;
    if (model.health === "healthy") return "positive" as const;
    if (model.health === "unhealthy") return "negative" as const;
    if (model.health === "stale") return "warning" as const;
    return "neutral" as const;
  };

  const healthLabel = (model: ModelEndpoint) =>
    model.enabled ? t(`models.health.${model.health}` as I18nKey) : t("models.disabled");

  const runCheck = async (model: ModelEndpoint) => {
    try {
      const accepted = await startCheck.mutateAsync(model.id);
      setPendingCheck({ modelId: model.id, checkId: accepted.check_id });
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  const openCreate = () => {
    setFormError(null);
    setForm(emptyForm());
  };

  const openEdit = (model: ModelEndpoint) => {
    setFormError(null);
    setForm({
      id: model.id,
      name: model.name,
      endpoint: model.endpoint ?? "",
      adapter: model.adapter,
      modelKey: model.model_key,
      credentialRef: "",
      enabled: model.enabled,
      version: model.version,
    });
  };

  const submitForm = async () => {
    if (!form) return;
    setFormError(null);
    try {
      if (form.id === null) {
        await createModel.mutateAsync({
          name: form.name.trim(),
          endpoint: form.endpoint.trim(),
          adapter: form.adapter,
          model_key: form.modelKey.trim(),
          enabled: form.enabled,
          ...(form.credentialRef.trim() ? { credential_ref: form.credentialRef.trim() } : {}),
        });
        toast?.show({ message: t("models.created", { name: form.name.trim() }), type: ToastType.info });
      } else {
        await updateModel.mutateAsync({
          id: form.id,
          version: form.version,
          patch: {
            name: form.name.trim(),
            endpoint: form.endpoint.trim(),
            adapter: form.adapter,
            model_key: form.modelKey.trim(),
            enabled: form.enabled,
            ...(form.credentialRef.trim() ? { credential_ref: form.credentialRef.trim() } : {}),
          },
        });
        toast?.show({ message: t("models.updated", { name: form.name.trim() }), type: ToastType.info });
      }
      setForm(null);
    } catch (error) {
      setFormError(errorMessage(error));
    }
  };

  const confirmDelete = async () => {
    if (!deleting) return;
    const target = deleting;
    setDeleting(null);
    try {
      await deleteModel.mutateAsync({ id: target.id, version: target.version });
      toast?.show({ message: t("models.deleted", { name: target.name }), type: ToastType.info });
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  const runCompatibility = async () => {
    if (!bindModel || typeof bindProjectId !== "number") return;
    try {
      const result = await checkCompatibility.mutateAsync({ id: bindModel.id, projectId: bindProjectId });
      setCompatibility(result);
      if (Object.keys(result.proposed_label_map).length && !labelMapText.trim()) {
        setLabelMapText(
          Object.entries(result.proposed_label_map)
            .map(([key, value]) => `${key}=${value}`)
            .join("\n"),
        );
      }
    } catch (error) {
      setCompatibility(null);
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  const parseLabelMap = (text: string): Record<string, string> => {
    const labelMap: Record<string, string> = {};
    for (const line of text.split("\n")) {
      const [key, value] = line.split(/[:=]/).map((part) => (part ?? "").trim());
      if (key && value) labelMap[key] = value;
    }
    return labelMap;
  };

  const submitBind = async () => {
    if (!bindModel || typeof bindProjectId !== "number") return;
    const labelMap = parseLabelMap(labelMapText);
    try {
      await updateBinding.mutateAsync({
        id: bindProjectId,
        modelId: bindModel.id,
        labelMap: Object.keys(labelMap).length ? labelMap : undefined,
        expectedEndpointRevision: compatibility?.endpoint_revision ?? bindModel.version,
      });
      toast?.show({ message: t("models.bindDone"), type: ToastType.info });
      setBindModel(null);
      setCompatibility(null);
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  const confirmUnbind = async () => {
    if (typeof bindProjectId !== "number") return;
    try {
      await updateBinding.mutateAsync({ id: bindProjectId, modelId: null });
      toast?.show({ message: t("models.unbound"), type: ToastType.info });
      setUnbinding(false);
      setBindModel(null);
      setCompatibility(null);
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  const columns = useMemo<ExtendedDataTableColumnDef<ModelEndpoint>[]>(
    () => [
      {
        id: "name",
        header: t("models.column.name"),
        size: 210,
        cell: ({ row }) => (
          <div className="flex flex-col gap-tightest">
            <span className="font-medium truncate">{row.original.name}</span>
            <span className="text-xs text-neutral-content-subtler truncate">{row.original.endpoint ?? "—"}</span>
          </div>
        ),
      },
      {
        id: "adapter",
        header: t("models.column.adapter"),
        size: 120,
        cell: ({ row }) => (
          <Badge variant="neutral" look="ghost">
            {t(`models.adapter.${row.original.adapter}` as I18nKey)}
          </Badge>
        ),
      },
      {
        id: "capabilities",
        header: t("models.column.capabilities"),
        size: 152,
        cell: ({ row }) => (
          <div className="flex flex-wrap gap-tightest">
            {row.original.capabilities.control_types.length === 0 ? (
              <span className="text-neutral-content-subtler">—</span>
            ) : (
              row.original.capabilities.control_types.map((type) => (
                <Badge key={type} variant="primary" look="ghost">
                  {t(TASK_LABEL[type] ?? "models.task.generic")}
                </Badge>
              ))
            )}
          </div>
        ),
      },
      {
        id: "version",
        header: t("models.column.version"),
        size: 108,
        cell: ({ row }) => (
          <div className="flex flex-col">
            <span className="truncate">{row.original.model_version ?? "—"}</span>
            <span className="text-xs text-neutral-content-subtler">
              {t("models.bound", { n: row.original.bound_project_count })}
            </span>
          </div>
        ),
      },
      {
        id: "health",
        header: t("models.column.health"),
        size: 155,
        cell: ({ row }) => (
          <div className="flex flex-col gap-tightest">
            <div className="flex items-center gap-tightest">
              <Badge variant={healthVariant(row.original)}>{healthLabel(row.original)}</Badge>
              {row.original.latency_ms !== null && (
                <span className="text-xs text-neutral-content-subtle">
                  {t("models.latency", { n: row.original.latency_ms })}
                </span>
              )}
            </div>
            {row.original.health === "stale" && (
              <span className="text-xs text-warning-content">{t("models.staleHint")}</span>
            )}
            {row.original.checked_at && (
              <span className="text-xs text-neutral-content-subtler">{formatDateTime(row.original.checked_at)}</span>
            )}
          </div>
        ),
      },
      {
        id: "actions",
        header: t("common.actions"),
        size: 220,
        cell: ({ row }) => (
          <div className="flex flex-wrap items-center gap-tightest">
            {canManage && (
              <Button
                size="small"
                look="ghost"
                variant="neutral"
                className="px-tightest h-6"
                onClick={() => runCheck(row.original)}
                disabled={startCheck.isPending}
                aria-label={`${row.original.name} ${t("models.check")}`}
                data-testid={`mzs-model-check-${row.original.id}`}
              >
                <ArrowsClockwiseIcon className="w-4 h-4" />
              </Button>
            )}
            {canBind && (
              <RowAction
                onClick={() => {
                  setBindModel(row.original);
                  setBindProjectId("");
                  setLabelMapText("");
                  setCompatibility(null);
                }}
                testId={`mzs-model-bind-${row.original.id}`}
              >
                {t("models.bind")}
              </RowAction>
            )}
            {canManage && (
              <RowAction onClick={() => openEdit(row.original)} testId={`mzs-model-edit-${row.original.id}`}>
                {t("common.edit")}
              </RowAction>
            )}
            {canManage && (
              <RowAction
                danger
                onClick={() => setDeleting(row.original)}
                testId={`mzs-model-delete-${row.original.id}`}
              >
                {t("common.delete")}
              </RowAction>
            )}
          </div>
        ),
      },
    ],
    [t, canManage, canBind, startCheck.isPending],
  );

  if (accessLoading) return <LoadingState rows={6} />;
  if (!canView) return <NoPermissionState />;

  const data = modelsQuery.data;

  return (
    <PageLayout
      title={t("models.title")}
      description={t("models.description")}
      actions={
        canManage ? (
          <Button onClick={openCreate} data-testid="mzs-model-create">
            {t("models.create")}
          </Button>
        ) : undefined
      }
      filters={
        <>
          <SearchInput
            size="small"
            value={query}
            placeholder={t("models.search")}
            onChange={(event) => {
              setQuery(event.target.value);
              setPage(1);
            }}
            data-testid="mzs-model-search"
          />
          <Select
            size="small"
            value={adapter}
            options={[
              { value: "", label: t("models.filter.adapter") },
              ...ADAPTERS.map((value) => ({ value, label: t(`models.adapter.${value}` as I18nKey) })),
            ]}
            onChange={(value: string) => {
              setAdapter(value);
              setPage(1);
            }}
            dataTestid="mzs-model-adapter-filter"
            aria-label={t("models.column.adapter")}
          />
          <Select
            size="small"
            value={status}
            options={[
              { value: "", label: t("models.filter.status") },
              ...STATUSES.map((value) => ({
                value,
                label: value === "disabled" ? t("models.disabled") : t(`models.health.${value}` as I18nKey),
              })),
            ]}
            onChange={(value: string) => {
              setStatus(value);
              setPage(1);
            }}
            dataTestid="mzs-model-status-filter"
            aria-label={t("models.column.health")}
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
      {modelsQuery.isLoading ? (
        <LoadingState rows={5} />
      ) : modelsQuery.isError ? (
        <ErrorState error={modelsQuery.error} onRetry={() => modelsQuery.refetch()} />
      ) : (
        <DataTable
          data={models}
          columns={columns}
          enableSorting={false}
          layoutScroll="page"
          getRowId={(row) => String(row.id)}
          emptyState={{ title: t("state.empty.title"), description: t("state.empty.description") }}
          dataTestId="mzs-models-table"
        />
      )}

      <ModalWindow
        open={form !== null}
        onOpenChange={(open) => {
          if (!open) setForm(null);
        }}
        title={form?.id === null ? t("models.createTitle") : t("models.editTitle")}
        size="small"
        dataTestId="mzs-model-modal"
        footer={
          <div className="flex justify-end gap-tight">
            <Button look="outlined" variant="neutral" onClick={() => setForm(null)}>
              {t("common.cancel")}
            </Button>
            <Button
              onClick={submitForm}
              waiting={createModel.isPending || updateModel.isPending}
              data-testid="mzs-model-save"
            >
              {t("common.save")}
            </Button>
          </div>
        }
      >
        {form && (
          <div className="flex flex-col gap-wide">
            <label className="flex flex-col gap-tightest text-sm">
              <span>
                {t("models.field.name")} <span className="text-negative-content">*</span>
              </span>
              <Input
                value={form.name}
                onChange={(event) => setForm({ ...form, name: event.target.value })}
                data-testid="mzs-model-name"
              />
            </label>

            <label className="flex flex-col gap-tightest text-sm">
              <span>
                {t("models.field.endpoint")} <span className="text-negative-content">*</span>
              </span>
              <Input
                value={form.endpoint}
                placeholder="http://127.0.0.1:9091"
                onChange={(event) => setForm({ ...form, endpoint: event.target.value })}
                data-testid="mzs-model-endpoint"
              />
            </label>

            <label className="flex flex-col gap-tightest text-sm">
              <span>{t("models.field.adapter")}</span>
              <Select
                value={form.adapter}
                options={ADAPTERS.map((value) => ({ value, label: t(`models.adapter.${value}` as I18nKey) }))}
                onChange={(value: "native_v1" | "ls_ml") => setForm({ ...form, adapter: value })}
                dataTestid="mzs-model-adapter"
                aria-label={t("models.field.adapter")}
              />
            </label>

            <label className="flex flex-col gap-tightest text-sm">
              <span>
                {t("models.field.modelKey")} <span className="text-negative-content">*</span>
              </span>
              <Input
                value={form.modelKey}
                onChange={(event) => setForm({ ...form, modelKey: event.target.value })}
                data-testid="mzs-model-key"
              />
            </label>

            <label className="flex flex-col gap-tightest text-sm">
              <span>{t("models.field.credential")}</span>
              <Input
                value={form.credentialRef}
                onChange={(event) => setForm({ ...form, credentialRef: event.target.value })}
                data-testid="mzs-model-credential"
              />
              <span className="text-xs text-neutral-content-subtler">{t("models.credentialHint")}</span>
            </label>

            <Toggle
              checked={form.enabled}
              onChange={(event) => setForm({ ...form, enabled: event.target.checked })}
              label={t("models.field.enabled")}
              data-testid="mzs-model-enabled"
            />

            {formError && (
              <p className="text-sm text-negative-content" role="alert" data-testid="mzs-model-form-error">
                {formError}
              </p>
            )}
          </div>
        )}
      </ModalWindow>

      <ModalWindow
        open={bindModel !== null}
        onOpenChange={(open) => {
          if (!open) setBindModel(null);
        }}
        title={t("models.bindTitle")}
        size="small"
        dataTestId="mzs-model-bind-modal"
        footer={
          <div className="flex justify-end gap-tight">
            <Button look="outlined" variant="neutral" onClick={() => setBindModel(null)}>
              {t("common.cancel")}
            </Button>
            {bindingQuery.data && typeof bindProjectId === "number" ? (
              <Button
                variant="negative"
                look="outlined"
                onClick={() => setUnbinding(true)}
                data-testid="mzs-model-unbind"
              >
                {t("models.unbind")}
              </Button>
            ) : (
              <Button
                onClick={submitBind}
                waiting={updateBinding.isPending}
                disabled={compatibility ? !compatibility.compatible : false}
                data-testid="mzs-model-bind-confirm"
              >
                {t("models.bindConfirm")}
              </Button>
            )}
          </div>
        }
      >
        {bindModel && (
          <div className="flex flex-col gap-wide">
            <label className="flex flex-col gap-tightest text-sm">
              <span>{t("models.bindProject")}</span>
              <Select
                value={bindProjectId}
                options={[
                  { value: "" as const, label: t("models.bindProjectPlaceholder") },
                  ...projects.map((project) => ({ value: project.id, label: project.title })),
                ]}
                onChange={(value: number | "") => {
                  setBindProjectId(value);
                  setCompatibility(null);
                }}
                dataTestid="mzs-model-bind-project"
                aria-label={t("models.bindProject")}
              />
            </label>

            {typeof bindProjectId === "number" && bindingQuery.data && (
              <p className="text-sm" data-testid="mzs-model-bind-current">
                {t("models.bindCurrent", { name: projectName(bindingQuery.data.model_id) })}
              </p>
            )}

            <div className="flex flex-col gap-tightest">
              <span className="text-sm">{t("models.bindLabelMap")}</span>
              <textarea
                className="min-h-[80px] rounded-small border border-neutral-border bg-neutral-surface p-tight text-sm"
                value={labelMapText}
                placeholder="车辆=car"
                onChange={(event) => setLabelMapText(event.target.value)}
                data-testid="mzs-model-label-map"
              />
              <span className="text-xs text-neutral-content-subtler">{t("models.bindLabelMapHint")}</span>
            </div>

            <div className="flex items-center gap-tight">
              <Button
                look="outlined"
                size="small"
                variant="neutral"
                leading={<LinkIcon className="w-4 h-4" />}
                onClick={runCompatibility}
                disabled={typeof bindProjectId !== "number"}
                data-testid="mzs-model-compat-check"
              >
                {t("models.bindCheck")}
              </Button>
              {compatibility && (
                <span
                  className={`text-sm ${compatibility.compatible ? "text-positive-content" : "text-negative-content"}`}
                  data-testid="mzs-model-compat-result"
                >
                  {compatibility.compatible
                    ? t("models.bindCompatible", { count: compatibility.capabilities.control_types.length })
                    : t("models.bindIncompatible", {
                        reason: compatibility.issues.map((issue) => issue.message).join("；"),
                      })}
                </span>
              )}
            </div>
          </div>
        )}
      </ModalWindow>

      <ConfirmDialog
        open={unbinding}
        onOpenChange={(open) => {
          if (!open) setUnbinding(false);
        }}
        title={t("models.unbind")}
        okText={t("models.unbind")}
        cancelText={t("common.cancel")}
        buttonLook="negative"
        onOk={confirmUnbind}
        dataTestId="mzs-model-unbind-dialog"
      >
        {bindModel && typeof bindProjectId === "number"
          ? t("models.unbindConfirm", { model: bindModel.name, project: projectName(bindProjectId) })
          : ""}
      </ConfirmDialog>

      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(open) => {
          if (!open) setDeleting(null);
        }}
        title={t("models.deleteTitle")}
        okText={t("common.delete")}
        cancelText={t("common.cancel")}
        buttonLook="negative"
        onOk={confirmDelete}
        dataTestId="mzs-model-delete-dialog"
      >
        {deleting ? (
          <span className="flex flex-col gap-tight">
            <span>{t("models.deleteConfirm", { name: deleting.name })}</span>
            {deleting.bound_project_count > 0 && (
              <span className="text-negative-content">
                {t("models.deleteBoundHint", { n: deleting.bound_project_count })}
              </span>
            )}
          </span>
        ) : null}
      </ConfirmDialog>
    </PageLayout>
  );
};
