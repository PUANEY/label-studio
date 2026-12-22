import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Form, Input, Select, Switch, Typography } from "antd5";
import { useEffect, useRef, useState } from "react";
import { mzsRequest } from "../../api";
import { useDeliveryFormats } from "../../api/hooks";
import { useErrorMessage } from "../../components/StateViews";
import { useI18n } from "../../i18n";
import type { DeliveryAccepted, DeliveryCreate } from "../../types";
import { FormModal } from "../../ui";
import { MAX_SELECTED_TASKS, parseTaskIds } from "./deliveryFlow";

interface Fields {
  projectId?: number;
  name: string;
  format?: string;
  scope: "all" | "selected";
  taskIds?: string;
  includeMedia?: boolean;
}

interface Props {
  projects?: { id: number; title: string }[];
  selection?: { projectId: number; projectTitle: string; taskIds: number[] };
  onClose: () => void;
  onCreated: (result: DeliveryAccepted) => void;
}

export function DeliveryCreateModal({ projects = [], selection, onClose, onCreated }: Props) {
  const { t, isZh } = useI18n();
  const errorMessage = useErrorMessage();
  const [form] = Form.useForm<Fields>();
  const [error, setError] = useState<string>();
  const projectId = Form.useWatch("projectId", form) ?? selection?.projectId;
  const scope = Form.useWatch("scope", form);
  const format = Form.useWatch("format", form);
  const formatsQuery = useDeliveryFormats(projectId);
  const formats = formatsQuery.data?.formats ?? [];
  const queryClient = useQueryClient();
  const attempt = useRef<{ payload: string; key: string }>();
  const inFlight = useRef(false);
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const create = useMutation({
    mutationFn: async ({ input, key }: { input: DeliveryCreate; key: string }) => {
      const { data } = await mzsRequest<DeliveryAccepted>("POST", "/deliveries", { body: input, idempotencyKey: key });
      if (!data) throw new Error(t("state.error.title"));
      return data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["mzs", "deliveries"] });
      queryClient.invalidateQueries({ queryKey: ["mzs", "jobs"] });
    },
  });

  const taskIdError = isZh
    ? `请输入不超过 ${MAX_SELECTED_TASKS} 个正整数任务 ID。`
    : `Enter up to ${MAX_SELECTED_TASKS} positive integer task IDs.`;
  const submit = async (values: Fields) => {
    if (inFlight.current || !projectId || !values.format || !formats.some((f) => f.key === values.format && f.enabled))
      return;
    const taskIds =
      selection?.taskIds ?? (values.scope === "selected" ? parseTaskIds(values.taskIds ?? "") : undefined);
    if ((selection || values.scope === "selected") && (!taskIds?.length || taskIds.length > MAX_SELECTED_TASKS)) {
      setError(taskIdError);
      return;
    }
    const input: DeliveryCreate = {
      project_id: projectId,
      name: values.name.trim(),
      format: values.format,
      scope: taskIds ? { type: "selected", task_ids: taskIds } : { type: "all" },
      ...(values.includeMedia === undefined ? {} : { include_media: values.includeMedia }),
    };
    const payload = JSON.stringify(input);
    if (attempt.current?.payload !== payload) attempt.current = { payload, key: crypto.randomUUID() };
    setError(undefined);
    inFlight.current = true;
    try {
      const result = await create.mutateAsync({ input, key: attempt.current.key });
      if (mounted.current) onCreated(result);
    } catch (failure) {
      if (mounted.current) setError(errorMessage(failure));
    } finally {
      inFlight.current = false;
    }
  };

  return (
    <FormModal<Fields>
      open
      title={t("deliveries.createTitle")}
      okText={t("common.create")}
      cancelText={t("common.cancel")}
      loading={create.isLoading}
      disabled={!formats.some((item) => item.enabled && item.key === format)}
      onCancel={onClose}
      onSubmit={submit}
      formProps={{ form, initialValues: { projectId: selection?.projectId, scope: "all" } }}
    >
      {selection ? (
        <Form.Item label={t("deliveries.field.project")}>
          <Typography.Text strong>{selection.projectTitle}</Typography.Text>
        </Form.Item>
      ) : (
        <Form.Item name="projectId" label={t("deliveries.field.project")} rules={[{ required: true }]}>
          <Select
            showSearch
            optionFilterProp="label"
            placeholder={t("deliveries.filter.project")}
            options={projects.map((project) => ({ value: project.id, label: project.title }))}
            onChange={() => form.setFieldsValue({ format: undefined, includeMedia: undefined })}
            data-testid="mzs-delivery-project"
          />
        </Form.Item>
      )}
      <Form.Item
        name="name"
        label={t("deliveries.field.name")}
        rules={[{ required: true, whitespace: true, max: 255 }]}
      >
        <Input data-testid="mzs-delivery-name" maxLength={255} />
      </Form.Item>
      <Form.Item name="format" label={t("deliveries.field.format")} rules={[{ required: true }]}>
        <Select
          disabled={!projectId}
          loading={formatsQuery.isFetching}
          placeholder={t("deliveries.filter.format")}
          options={formats.map((item) => ({
            value: item.key,
            disabled: !item.enabled,
            label: item.enabled
              ? item.key
              : `${item.key} · ${t("deliveries.formatUnavailable", { reason: item.reason ?? "" })}`,
          }))}
          data-testid="mzs-delivery-format"
        />
      </Form.Item>
      {formatsQuery.isError && <Alert type="error" showIcon message={errorMessage(formatsQuery.error)} />}
      {selection ? (
        <Form.Item label={t("deliveries.field.scope")}>
          <Typography.Text data-testid="mzs-delivery-selection">
            {isZh ? `已选 ${selection.taskIds.length} 个任务` : `${selection.taskIds.length} selected tasks`}
          </Typography.Text>
        </Form.Item>
      ) : (
        <>
          <Form.Item name="scope" label={t("deliveries.field.scope")}>
            <Select
              options={[
                { value: "all", label: t("deliveries.scope.all") },
                { value: "selected", label: t("deliveries.scope.selected") },
              ]}
              data-testid="mzs-delivery-scope"
            />
          </Form.Item>
          {scope === "selected" && (
            <Form.Item
              name="taskIds"
              label={t("deliveries.field.taskIds")}
              rules={[
                {
                  validator: (_, value: string | undefined) =>
                    parseTaskIds(value ?? "") ? Promise.resolve() : Promise.reject(new Error(taskIdError)),
                },
              ]}
            >
              <Input placeholder="1001, 1002" data-testid="mzs-delivery-task-ids" />
            </Form.Item>
          )}
        </>
      )}
      {format === "ASR_MANIFEST" ? (
        <Form.Item
          name="includeMedia"
          label={t("deliveries.field.includeMedia")}
          valuePropName="checked"
          initialValue={true}
          extra={t("deliveries.includeMediaHint")}
          preserve={false}
        >
          <Switch />
        </Form.Item>
      ) : formats.find((item) => item.key === format)?.includes_media ? (
        <Typography.Paragraph type="secondary">{t("deliveries.field.includeMedia")}</Typography.Paragraph>
      ) : null}
      {error && <Alert type="error" showIcon message={error} data-testid="mzs-delivery-form-error" />}
    </FormModal>
  );
}
