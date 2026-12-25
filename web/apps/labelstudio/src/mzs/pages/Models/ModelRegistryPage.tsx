import { useEffect, useMemo, useState } from "react";
import { LinkOutlined, PlusOutlined, ReloadOutlined } from "ant-design-icons5";
import {
  Alert,
  Button,
  Card,
  Flex,
  Form,
  Input,
  Modal,
  Select,
  Skeleton,
  Switch,
  Typography,
  notification,
  type TableColumnsType,
} from "antd5";
import {
  useCheckCompatibility,
  useCreateModel,
  useDeleteModel,
  useModelCheck,
  useModelProjectCompatibilities,
  useModels,
  usePermissions,
  useProject,
  useProjectModelBinding,
  useProjects,
  useStartModelCheck,
  useUpdateModel,
  useUpdateModelBinding,
} from "../../api/hooks";
import { NoPermissionState, useErrorMessage } from "../../components/StateViews";
import { formatDateTime, useI18n } from "../../i18n";
import type { Compatibility, ModelAdapter, ModelEndpoint, ModelStatus } from "../../types";
import { DangerConfirm, DataTable, EmptyState, FilterBar, FormModal, StatusTag, type StatusTone } from "../../ui";
import { PageLayout } from "../../components/PageLayout";

const ADAPTERS = ["native_v1", "ls_ml"] as const;
const STATUSES = ["healthy", "unhealthy", "stale", "unknown", "disabled"] as const;
const HEALTH_TONES: Record<ModelEndpoint["health"], StatusTone> = {
  healthy: "success",
  unhealthy: "error",
  stale: "warning",
  unknown: "neutral",
};
const TASK_LABEL: Record<string, string> = {
  rectanglelabels: "models.task.detection",
  boundingboxlabels: "models.task.detection",
  polygonlabels: "models.task.segmentation",
  choices: "models.task.classification",
  textarea: "models.task.text",
};

const taskLabelKey = (type: string, modalities: readonly string[] = []) => {
  const normalized = type.toLowerCase();
  if (normalized === "choices") {
    const normalizedModalities = modalities.map((modality) => modality.toLowerCase());
    if (normalizedModalities.includes("text")) return "models.task.text";
    if (normalizedModalities.includes("audio")) return "models.task.audio";
    if (normalizedModalities.includes("video")) return "models.task.video";
    if (normalizedModalities.includes("timeseries")) return "models.task.timeseries";
  }
  return TASK_LABEL[normalized] ?? "models.task.generic";
};

interface ModelFormValues {
  name: string;
  endpoint: string;
  adapter: ModelAdapter;
  modelKey: string;
  credentialRef?: string;
  enabled: boolean;
}

const NEW_MODEL: ModelFormValues = { name: "", endpoint: "", adapter: "native_v1", modelKey: "", enabled: true };

const parseLabelMap = (text: string): Record<string, string> =>
  Object.fromEntries(
    text.split("\n").flatMap((line) => {
      const [key, value] = line.split(/[:=]/).map((part) => part.trim());
      return key && value ? [[key, value]] : [];
    }),
  );

export const ModelRegistryPage = () => {
  const { t } = useI18n();
  const [notice, noticeHolder] = notification.useNotification();
  const errorMessage = useErrorMessage();
  const { has, isLoading: accessLoading } = usePermissions();
  const canView = !accessLoading && has("models.view");
  const canManage = canView && has("models.manage");
  const canBind = canView && has("models.bind") && has("projects.view");

  const [query, setQuery] = useState("");
  const [adapter, setAdapter] = useState<ModelAdapter>();
  const [status, setStatus] = useState<ModelStatus>();
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [editing, setEditing] = useState<ModelEndpoint | null>();
  const [formError, setFormError] = useState<string>();
  const [deleting, setDeleting] = useState<ModelEndpoint>();
  const [viewingBoundModel, setViewingBoundModel] = useState<ModelEndpoint>();
  const [bindModel, setBindModel] = useState<ModelEndpoint>();
  const [bindProjectId, setBindProjectId] = useState<number>();
  const [labelMapText, setLabelMapText] = useState("");
  const [compatibility, setCompatibility] = useState<Compatibility>();
  const [unbinding, setUnbinding] = useState(false);
  const [pendingCheck, setPendingCheck] = useState<{ modelId: number; checkId: string }>();

  const params = useMemo(
    () => ({ q: query.trim() || undefined, adapter, status, page, page_size: pageSize }),
    [query, adapter, status, page, pageSize],
  );
  const modelsQuery = useModels(params, { enabled: canView });
  const projectsQuery = useProjects({ page_size: 100 }, { enabled: canBind && !!bindModel });
  const projectQuery = useProject(bindProjectId, { enabled: canBind && !!bindModel });
  const projectVersion =
    projectQuery.isSuccess && !projectQuery.isFetching ? projectQuery.data.project.version : undefined;
  const bindingQuery = useProjectModelBinding(bindProjectId, { enabled: canBind && !!bindModel });
  const projects = useMemo(() => projectsQuery.data?.results ?? [], [projectsQuery.data]);
  const bindModelAvailable = !!bindModel && bindModel.enabled && bindModel.health === "healthy";
  const projectIds = useMemo(
    () => (canBind && bindModel ? projects.map(({ id }) => id) : []),
    [bindModel, canBind, projects],
  );
  const compatibilityQueries = useModelProjectCompatibilities(bindModel?.id, projectIds, {
    enabled: canBind && bindModelAvailable,
  });
  const checkReport = useModelCheck(pendingCheck?.modelId, pendingCheck?.checkId, {
    enabled: canManage && !!pendingCheck,
  });
  const createModel = useCreateModel();
  const updateModel = useUpdateModel();
  const deleteModel = useDeleteModel();
  const startCheck = useStartModelCheck();
  const checkCompatibility = useCheckCompatibility();
  const updateBinding = useUpdateModelBinding();

  useEffect(() => {
    if (canManage) return;
    setEditing(undefined);
    setDeleting(undefined);
    setPendingCheck(undefined);
  }, [canManage]);

  useEffect(() => {
    if (canBind) return;
    setBindModel(undefined);
    setUnbinding(false);
  }, [canBind]);

  const { refetch: refetchModels } = modelsQuery;
  useEffect(() => {
    if (!canManage || !pendingCheck) return;
    const status = checkReport.data?.status;
    if (!checkReport.isError && status !== "succeeded" && status !== "failed") return;
    setPendingCheck(undefined);
    void refetchModels().then(({ data }) => {
      if (status === "succeeded") {
        const model = data?.results.find(({ id }) => id === pendingCheck.modelId);
        notice.success({ message: t("models.checkPassed", { n: model?.latency_ms ?? 0 }) });
      } else if (status === "failed") {
        notice.error({ message: t("models.checkFailed"), description: checkReport.data?.message || undefined });
      } else {
        notice.error({ message: t("models.checkFailed"), description: errorMessage(checkReport.error) });
      }
    });
  }, [
    canManage,
    checkReport.data,
    checkReport.error,
    checkReport.isError,
    errorMessage,
    notice,
    pendingCheck,
    refetchModels,
    t,
  ]);

  const runCheck = async (model: ModelEndpoint) => {
    try {
      const { check_id } = await startCheck.mutateAsync(model.id);
      setPendingCheck({ modelId: model.id, checkId: check_id });
    } catch (error) {
      notice.error({ message: errorMessage(error) });
    }
  };

  const openEditor = (model: ModelEndpoint | null) => {
    setFormError(undefined);
    setEditing(model);
  };

  const submitForm = async (values: ModelFormValues) => {
    if (!canManage || editing === undefined) return;
    setFormError(undefined);
    const credentialRef = values.credentialRef?.trim();
    const patch = {
      name: values.name.trim(),
      endpoint: values.endpoint.trim(),
      adapter: values.adapter,
      model_key: values.modelKey.trim(),
      enabled: values.enabled,
      ...(credentialRef ? { credential_ref: credentialRef } : {}),
    };
    try {
      if (editing) {
        await updateModel.mutateAsync({ id: editing.id, version: editing.version, patch });
      } else {
        await createModel.mutateAsync(patch);
      }
      notice.success({ message: t(editing ? "models.updated" : "models.created", { name: patch.name }) });
      setEditing(undefined);
    } catch (error) {
      setFormError(errorMessage(error));
    }
  };

  const confirmDelete = async () => {
    if (!canManage || !deleting) return;
    try {
      await deleteModel.mutateAsync({ id: deleting.id, version: deleting.version });
      notice.success({ message: t("models.deleted", { name: deleting.name }) });
      setDeleting(undefined);
    } catch (error) {
      notice.error({ message: errorMessage(error) });
    }
  };

  const openBinding = (model: ModelEndpoint, projectId?: number) => {
    if (projectId === undefined && (!model.enabled || model.health !== "healthy")) return;
    setBindModel(model);
    setBindProjectId(projectId);
    setLabelMapText("");
    setCompatibility(undefined);
  };

  const runCompatibility = async () => {
    if (!canBind || !bindModel || bindProjectId === undefined) return;
    try {
      const result = await checkCompatibility.mutateAsync({
        id: bindModel.id,
        projectId: bindProjectId,
        labelMap: labelMapText.trim() ? parseLabelMap(labelMapText) : undefined,
      });
      setCompatibility(result);
      setLabelMapText((current) =>
        current.trim()
          ? current
          : Object.entries(result.proposed_label_map)
              .map(([key, value]) => `${key}=${value}`)
              .join("\n"),
      );
    } catch (error) {
      setCompatibility(undefined);
      notice.error({ message: errorMessage(error) });
    }
  };

  const endpointRevision = compatibility?.compatible ? compatibility.endpoint_revision : undefined;

  const submitBinding = async (unbind: boolean) => {
    if (!canBind || !bindModel || bindProjectId === undefined || projectVersion == null) return;
    const wasBound = !!currentBinding;
    try {
      if (unbind) {
        await updateBinding.mutateAsync({ id: bindProjectId, projectVersion, modelId: null });
      } else {
        if (endpointRevision == null) return;
        await updateBinding.mutateAsync({
          id: bindProjectId,
          projectVersion,
          modelId: bindModel.id,
          labelMap: parseLabelMap(labelMapText),
          expectedEndpointRevision: endpointRevision,
        });
      }
      notice.success({
        message: t(unbind ? "models.unbound" : wasBound ? "models.rebound" : "models.bindDone"),
      });
      setUnbinding(false);
      setBindModel(undefined);
    } catch (error) {
      notice.error({ message: errorMessage(error) });
    }
  };

  if (accessLoading) return <Skeleton active />;
  if (!canView) return <NoPermissionState />;

  const models = modelsQuery.data?.results ?? [];
  const currentBinding = bindingQuery.data;
  const currentModelName =
    currentBinding &&
    (models.find(({ id }) => id === currentBinding.model_id)?.name ?? String(currentBinding.model_id));
  const bindingBusy = checkCompatibility.isLoading || updateBinding.isLoading;
  const adapterOptions = ADAPTERS.map((value) => ({ value, label: t(`models.adapter.${value}`) }));
  const compatibilityByProject = new Map<number, { compatibility: Compatibility; alreadyBound: boolean }>();
  projectIds.forEach((projectId, index) => {
    const result = compatibilityQueries[index]?.data;
    if (result) compatibilityByProject.set(projectId, result);
  });
  const projectOptions = projects.map(({ id, title }) => {
    const entry = compatibilityByProject.get(id);
    if (entry?.alreadyBound) {
      return { value: id, label: t("models.projectAlreadyBoundRevalidate", { title }) };
    }
    if (entry && !entry.compatibility.compatible) {
      const reason =
        (entry.compatibility.issues ?? []).map((issue) => issue.message).join("；") || t("error.INCOMPATIBLE_CONFIG");
      return {
        value: id,
        label: `${title}（${t("models.bindIncompatible", { reason })}）`,
        disabled: true,
      };
    }
    return { value: id, label: title };
  });
  const healthLabel = (value: ModelStatus) =>
    value === "disabled" ? t("models.disabled") : t(`models.health.${value}`);
  const required = [{ required: true, whitespace: true, message: t("common.required") }];
  const columns: TableColumnsType<ModelEndpoint> = [
    {
      title: t("models.column.name"),
      key: "name",
      width: 240,
      ellipsis: { showTitle: true },
      render: (_, model) => (
        <Flex vertical>
          <Typography.Text strong>{model.name}</Typography.Text>
          {canManage && (
            <Typography.Text type="secondary" ellipsis>
              {model.endpoint ?? "—"}
            </Typography.Text>
          )}
        </Flex>
      ),
    },
    {
      title: t("models.column.adapter"),
      key: "adapter",
      width: 150,
      render: (_, model) => <StatusTag>{t(`models.adapter.${model.adapter}`)}</StatusTag>,
    },
    {
      title: t("models.column.capabilities"),
      key: "capabilities",
      width: 260,
      render: (_, model) => {
        const controls = model.capabilities.control_types ?? [];
        const modes = model.capabilities.modes ?? [];
        const modalities = model.capabilities.modalities ?? [];
        return controls.length || modes.length ? (
          <Flex wrap gap={4}>
            {controls.map((type) => (
              <StatusTag key={`control-${type}`} tone="processing">
                {t(taskLabelKey(type, modalities))}
              </StatusTag>
            ))}
            {modes.map((mode) => (
              <StatusTag key={`mode-${mode}`}>{t(`models.mode.${mode}`)}</StatusTag>
            ))}
          </Flex>
        ) : (
          "—"
        );
      },
    },
    {
      title: t("models.column.version"),
      key: "version",
      width: 190,
      render: (_, model) => (
        <Flex vertical>
          <Typography.Text>{model.model_version ?? "—"}</Typography.Text>
          {model.runtime && (
            <Typography.Text type="secondary" data-testid={`mzs-model-runtime-${model.id}`}>
              {[model.runtime.provider, model.runtime.device, model.runtime.arch].filter(Boolean).join(" · ")}
            </Typography.Text>
          )}
          {model.bound_project_count > 0 && model.bound_projects ? (
            <Button
              type="link"
              size="small"
              className="!h-auto !justify-start !px-0"
              onClick={() => setViewingBoundModel(model)}
              data-testid={`mzs-model-bound-projects-${model.id}`}
            >
              {t("models.viewBoundProjects", { n: model.bound_project_count })}
            </Button>
          ) : (
            <Typography.Text type="secondary">{t("models.bound", { n: model.bound_project_count })}</Typography.Text>
          )}
        </Flex>
      ),
    },
    {
      title: t("models.column.health"),
      key: "health",
      width: 180,
      render: (_, model) => (
        <Flex vertical gap={4}>
          <Flex align="center" wrap gap={4}>
            <StatusTag tone={model.enabled ? HEALTH_TONES[model.health] : "neutral"}>
              {healthLabel(model.enabled ? model.health : "disabled")}
            </StatusTag>
            {model.latency_ms !== null && (
              <Typography.Text type="secondary">{t("models.latency", { n: model.latency_ms })}</Typography.Text>
            )}
          </Flex>
          {model.health === "stale" && <Typography.Text type="warning">{t("models.staleHint")}</Typography.Text>}
          {model.checked_at && <Typography.Text type="secondary">{formatDateTime(model.checked_at)}</Typography.Text>}
        </Flex>
      ),
    },
  ];
  if (canManage || canBind) {
    columns.push({
      title: t("common.actions"),
      key: "actions",
      width: canManage ? 220 : 140,
      fixed: "right",
      render: (_, model) => (
        <Flex wrap align="center">
          {canManage && (
            <Button
              type="text"
              size="small"
              icon={<ReloadOutlined />}
              onClick={() => runCheck(model)}
              disabled={startCheck.isLoading || !!pendingCheck}
              loading={pendingCheck?.modelId === model.id}
              aria-label={`${model.name} ${t("models.check")}`}
              data-testid={`mzs-model-check-${model.id}`}
            />
          )}
          {canBind && (
            <Button
              type="link"
              size="small"
              disabled={!model.enabled || model.health !== "healthy"}
              title={!model.enabled || model.health !== "healthy" ? t("models.bindRequiresHealthy") : undefined}
              onClick={() => openBinding(model)}
              data-testid={`mzs-model-bind-${model.id}`}
            >
              {t("models.bind")}
            </Button>
          )}
          {canManage && (
            <Button
              type="link"
              size="small"
              onClick={() => openEditor(model)}
              data-testid={`mzs-model-edit-${model.id}`}
            >
              {t("common.edit")}
            </Button>
          )}
          {canManage && (
            <Button
              type="link"
              size="small"
              danger
              onClick={() => setDeleting(model)}
              data-testid={`mzs-model-delete-${model.id}`}
            >
              {t("common.delete")}
            </Button>
          )}
        </Flex>
      ),
    });
  }

  const filters = (
    <FilterBar label={t("models.title")}>
      <Input.Search
        allowClear
        value={query}
        aria-label={t("models.search")}
        placeholder={t("models.search")}
        style={{ width: "min(260px, 100%)" }}
        onChange={(event) => {
          setQuery(event.target.value);
          setPage(1);
        }}
        data-testid="mzs-model-search"
      />
      <Select
        allowClear
        value={adapter}
        options={adapterOptions}
        placeholder={t("models.filter.adapter")}
        onChange={(value) => {
          setAdapter(value);
          setPage(1);
        }}
        aria-label={t("models.column.adapter")}
        data-testid="mzs-model-adapter-filter"
        style={{ minWidth: 160 }}
      />
      <Select
        allowClear
        value={status}
        options={STATUSES.map((value) => ({ value, label: healthLabel(value) }))}
        placeholder={t("models.filter.status")}
        onChange={(value) => {
          setStatus(value);
          setPage(1);
        }}
        aria-label={t("models.column.health")}
        data-testid="mzs-model-status-filter"
        style={{ minWidth: 140 }}
      />
    </FilterBar>
  );

  return (
    <PageLayout
      title={t("models.title")}
      description={t("models.description")}
      actions={
        canManage && (
          <Button
            type="primary"
            icon={<PlusOutlined />}
            onClick={() => openEditor(null)}
            data-testid="mzs-model-create"
          >
            {t("models.create")}
          </Button>
        )
      }
    >
      <Card>
        <Flex vertical gap={12}>
          {filters}
          {noticeHolder}
          {modelsQuery.isError ? (
            <Alert
              showIcon
              type="error"
              message={errorMessage(modelsQuery.error)}
              action={<Button onClick={() => refetchModels()}>{t("common.retry")}</Button>}
            />
          ) : (
            <div data-testid={modelsQuery.data ? "mzs-models-table" : undefined}>
              <DataTable
                rowKey="id"
                dataSource={models}
                columns={columns}
                loading={modelsQuery.isFetching}
                scroll={{ x: 1240 }}
                locale={{
                  emptyText: modelsQuery.isLoading ? null : (
                    <EmptyState
                      description={
                        <Flex vertical>
                          <Typography.Text>{t("state.empty.title")}</Typography.Text>
                          <Typography.Text type="secondary">{t("state.empty.description")}</Typography.Text>
                        </Flex>
                      }
                    />
                  ),
                }}
                pagination={{
                  current: page,
                  pageSize,
                  total: modelsQuery.data?.count ?? 0,
                  showSizeChanger: true,
                  pageSizeOptions: [10, 20, 50, 100],
                  onChange: (nextPage, nextSize) => {
                    setPage(nextSize === pageSize ? nextPage : 1);
                    setPageSize(nextSize);
                  },
                }}
              />
            </div>
          )}
        </Flex>
      </Card>

      {viewingBoundModel && (
        <Modal
          open
          title={t("models.boundProjectsTitle", { model: viewingBoundModel.name })}
          onCancel={() => setViewingBoundModel(undefined)}
          footer={<Button onClick={() => setViewingBoundModel(undefined)}>{t("common.close")}</Button>}
          data-testid="mzs-model-bound-projects-dialog"
        >
          <Flex vertical gap={8}>
            {(viewingBoundModel.bound_projects ?? []).map((project) => (
              <Flex key={project.id} align="center" justify="space-between" gap={12}>
                <Typography.Text ellipsis={{ tooltip: project.title }}>{project.title}</Typography.Text>
                {canBind && (
                  <Button
                    type="link"
                    danger
                    size="small"
                    onClick={() => {
                      openBinding(viewingBoundModel, project.id);
                      setViewingBoundModel(undefined);
                    }}
                    data-testid={`mzs-model-bound-project-unbind-${project.id}`}
                  >
                    {t("models.unbind")}
                  </Button>
                )}
              </Flex>
            ))}
            {viewingBoundModel.bound_projects?.length === 0 && (
              <Typography.Text type="secondary">{t("models.noBoundProjects")}</Typography.Text>
            )}
          </Flex>
        </Modal>
      )}

      {canManage && editing !== undefined && (
        <FormModal<ModelFormValues>
          open
          title={t(editing ? "models.editTitle" : "models.createTitle")}
          okText={t("common.save")}
          cancelText={t("common.cancel")}
          loading={createModel.isLoading || updateModel.isLoading}
          onCancel={() => setEditing(undefined)}
          onSubmit={submitForm}
          formProps={{
            initialValues: editing
              ? {
                  name: editing.name,
                  endpoint: editing.endpoint ?? "",
                  adapter: editing.adapter,
                  modelKey: editing.model_key,
                  enabled: editing.enabled,
                }
              : NEW_MODEL,
          }}
        >
          <Form.Item name="name" label={t("models.field.name")} rules={required}>
            <Input data-testid="mzs-model-name" />
          </Form.Item>
          <Form.Item name="endpoint" label={t("models.field.endpoint")} rules={required}>
            <Input placeholder="http://127.0.0.1:9091" data-testid="mzs-model-endpoint" />
          </Form.Item>
          <Form.Item name="adapter" label={t("models.field.adapter")}>
            <Select options={adapterOptions} data-testid="mzs-model-adapter" />
          </Form.Item>
          <Form.Item name="modelKey" label={t("models.field.modelKey")} rules={required}>
            <Input data-testid="mzs-model-key" />
          </Form.Item>
          <Form.Item name="credentialRef" label={t("models.field.credential")} extra={t("models.credentialHint")}>
            <Input data-testid="mzs-model-credential" />
          </Form.Item>
          <Form.Item name="enabled" label={t("models.field.enabled")} valuePropName="checked">
            <Switch data-testid="mzs-model-enabled" />
          </Form.Item>
          {formError && <Alert type="error" showIcon message={formError} data-testid="mzs-model-form-error" />}
        </FormModal>
      )}

      {canBind && bindModel && (
        <Modal
          open
          title={currentBinding ? t("models.rebindTitle") : t("models.bindTitle")}
          maskClosable={false}
          keyboard={!bindingBusy}
          closable={!bindingBusy}
          onCancel={() => {
            if (!bindingBusy) setBindModel(undefined);
          }}
          footer={[
            <Button key="cancel" disabled={bindingBusy} onClick={() => setBindModel(undefined)}>
              {t("common.cancel")}
            </Button>,
            currentBinding ? (
              <Button
                key="unbind"
                danger
                disabled={bindingBusy || projectVersion == null}
                onClick={() => setUnbinding(true)}
                data-testid="mzs-model-unbind"
              >
                {t("models.unbind")}
              </Button>
            ) : null,
            <Button
              key="bind"
              type="primary"
              onClick={() => submitBinding(false)}
              loading={updateBinding.isLoading}
              disabled={projectVersion == null || !bindingQuery.isSuccess || bindingBusy || endpointRevision == null}
              data-testid="mzs-model-bind-confirm"
            >
              {t(currentBinding ? "models.rebindConfirm" : "models.bindConfirm")}
            </Button>,
          ]}
        >
          <Form layout="vertical" disabled={bindingBusy}>
            <Form.Item label={t("models.bindProject")} htmlFor="mzs-model-bind-project">
              <Select
                id="mzs-model-bind-project"
                value={bindProjectId}
                placeholder={t("models.bindProjectPlaceholder")}
                loading={projectsQuery.isFetching}
                options={projectOptions}
                onChange={(value) => {
                  setBindProjectId(value);
                  setCompatibility(undefined);
                  setLabelMapText("");
                }}
                data-testid="mzs-model-bind-project"
              />
            </Form.Item>
            {projectsQuery.isError && (
              <Alert
                type="error"
                message={errorMessage(projectsQuery.error)}
                action={<Button onClick={() => projectsQuery.refetch()}>{t("common.retry")}</Button>}
              />
            )}
            {projectQuery.isError && (
              <Alert
                type="error"
                message={errorMessage(projectQuery.error)}
                action={<Button onClick={() => projectQuery.refetch()}>{t("common.retry")}</Button>}
              />
            )}
            {bindingQuery.isError && (
              <Alert
                type="error"
                message={errorMessage(bindingQuery.error)}
                action={<Button onClick={() => bindingQuery.refetch()}>{t("common.retry")}</Button>}
              />
            )}
            <Form.Item
              label={t("models.bindLabelMap")}
              htmlFor="mzs-model-label-map"
              extra={t("models.bindLabelMapHint")}
            >
              <Input.TextArea
                id="mzs-model-label-map"
                rows={3}
                value={labelMapText}
                placeholder="car=车辆"
                onChange={(event) => {
                  setLabelMapText(event.target.value);
                  setCompatibility(undefined);
                }}
                data-testid="mzs-model-label-map"
              />
            </Form.Item>
            <Flex vertical gap={8} align="start">
              <Button
                icon={<LinkOutlined />}
                onClick={runCompatibility}
                loading={checkCompatibility.isLoading}
                disabled={bindProjectId === undefined}
                data-testid="mzs-model-compat-check"
              >
                {t("models.bindCheck")}
              </Button>
              {compatibility && (
                <Alert
                  showIcon
                  type={compatibility.compatible ? "success" : "error"}
                  data-testid="mzs-model-compat-result"
                  message={
                    compatibility.compatible
                      ? t("models.bindCompatible", { count: compatibility.capabilities.control_types.length })
                      : t("models.bindIncompatible", {
                          reason: compatibility.issues.map((issue) => issue.message).join("；"),
                        })
                  }
                />
              )}
            </Flex>
          </Form>
        </Modal>
      )}

      {canBind && bindModel && bindProjectId !== undefined && (
        <DangerConfirm
          open={unbinding}
          title={t("models.unbind")}
          confirmText={t("models.unbind")}
          cancelText={t("common.cancel")}
          loading={updateBinding.isLoading}
          disabled={projectVersion == null}
          onConfirm={() => submitBinding(true)}
          onCancel={() => setUnbinding(false)}
        >
          {t("models.unbindConfirm", {
            model: currentModelName ?? bindModel.name,
            project: projects.find(({ id }) => id === bindProjectId)?.title ?? String(bindProjectId),
          })}
        </DangerConfirm>
      )}
      {canManage && deleting && (
        <DangerConfirm
          open
          title={t("models.deleteTitle")}
          confirmText={t("common.delete")}
          cancelText={t("common.cancel")}
          loading={deleteModel.isLoading}
          onConfirm={confirmDelete}
          onCancel={() => setDeleting(undefined)}
        >
          <Flex vertical gap={8}>
            <Typography.Text>{t("models.deleteConfirm", { name: deleting.name })}</Typography.Text>
            {deleting.bound_project_count > 0 && (
              <Typography.Text type="danger">
                {t("models.deleteBoundHint", { n: deleting.bound_project_count })}
              </Typography.Text>
            )}
          </Flex>
        </DangerConfirm>
      )}
    </PageLayout>
  );
};
