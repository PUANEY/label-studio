import { Alert, Button, Card, Descriptions, Flex, Modal, Radio, Spin, Switch, Typography, notification } from "antd5";
import { useEffect, useRef, useState } from "react";
import { mzsRequest } from "../../api";
import { MzsApiError } from "../../api/client";
import {
  usePrelabelPolicy,
  usePrelabelPreview,
  useSubmitPrelabel,
  type PrelabelPreviewResult,
  type PrelabelScope,
} from "../../api/hooks";
import { useErrorMessage } from "../../components/StateViews";
import { useI18n } from "../../i18n";
import type { Job } from "../../types";

const SCOPES = ["unlabeled_without_prediction", "selected", "unlabeled", "all"] as const;
const COUNT_KEYS = ["total", "unlabeled", "unlabeled_without_prediction", "selected"] as const;

interface PrelabelTriggerModalProps {
  projectId: number;
  projectTitle: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  selectedTaskIds?: number[];
  /** The focused task for explicit single-task AI. */
  taskId?: number;
  onSubmitted?: (jobId: string) => void;
}

export const PrelabelTriggerModal = (props: PrelabelTriggerModalProps) => (
  <TriggerDialog key={`${props.projectId}:${props.taskId ?? "batch"}`} {...props} />
);

const TriggerDialog = ({
  projectId,
  projectTitle,
  open,
  onOpenChange,
  selectedTaskIds,
  taskId,
  onSubmitted,
}: PrelabelTriggerModalProps) => {
  const { t, isZh } = useI18n();
  const [notice, holder] = notification.useNotification();
  const errorMessage = useErrorMessage();
  const policyQuery = usePrelabelPolicy(projectId, { enabled: open });
  const { mutateAsync: runPreview } = usePrelabelPreview();
  const submit = useSubmitPrelabel();
  const [batchScope, setBatchScope] = useState<PrelabelScope>("unlabeled_without_prediction");
  const [batchOverwrite, setBatchOverwrite] = useState(false);
  const [verification, setVerification] = useState<{ key: string; counts?: PrelabelPreviewResult; error?: unknown }>();
  const [attempt, setAttempt] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const [submitError, setSubmitError] = useState<unknown>(null);
  const [submitting, setSubmitting] = useState(false);
  const submitLock = useRef(false);
  const active = useRef(false);

  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
    };
  }, []);

  const single = taskId !== undefined;
  const scope = single ? "selected" : batchScope;
  const overwrite = single || batchOverwrite;
  const taskIdsKey = single ? String(taskId) : [...new Set(selectedTaskIds)].sort((a, b) => a - b).join(",");
  const selectedEmpty = scope === "selected" && !taskIdsKey;
  const policy = policyQuery.data;
  const policyVersion = policy?.version;
  const canPreview = open && !selectedEmpty && !!policy?.enabled && !policyQuery.isError && !refreshing;
  const selectionKey = scope === "selected" ? taskIdsKey : "";
  const key = JSON.stringify([scope, selectionKey, overwrite, policyVersion, attempt]);
  const current = canPreview && verification?.key === key ? verification : undefined;
  const versionMismatch = current?.counts !== undefined && current.counts.policy_version !== policyVersion;
  const counts = versionMismatch ? undefined : current?.counts;
  const canSubmit = Boolean(counts && counts.eligible > 0 && !policyQuery.isFetching && !submitting);

  useEffect(() => {
    setVerification(undefined);
    if (!canPreview) return;
    let stale = false;
    runPreview({
      id: projectId,
      scope,
      taskIds: selectionKey ? selectionKey.split(",").map(Number) : undefined,
      overwrite,
    })
      .then((counts) => {
        if (!stale) setVerification({ key, counts });
      })
      .catch((error) => {
        if (!stale) setVerification({ key, error });
      });
    return () => {
      stale = true;
    };
  }, [canPreview, key, overwrite, projectId, runPreview, scope, selectionKey]);

  const refresh = async () => {
    setVerification(undefined);
    setRefreshing(true);
    try {
      await policyQuery.refetch();
    } finally {
      setAttempt((value) => value + 1);
      setRefreshing(false);
    }
  };

  const start = async () => {
    if (!canSubmit || !counts || submitLock.current) return;
    submitLock.current = true;
    setSubmitting(true);
    setSubmitError(null);
    try {
      let job: Job;
      if (single) {
        const { data } = await mzsRequest<Job>("POST", `/projects/${projectId}/tasks/${taskId}/prelabels`, {
          body: { reason: "manual" },
          idempotencyKey: crypto.randomUUID(),
        });
        job = data;
      } else {
        job = await submit.mutateAsync({
          id: projectId,
          scope,
          taskIds: selectionKey ? selectionKey.split(",").map(Number) : undefined,
          overwrite,
          policyVersion: counts.policy_version,
        });
      }
      onSubmitted?.(job.id);
      if (!active.current) return;
      notice.success({ message: t("prelabel.accepted", { number: job.number }) });
      onOpenChange(false);
    } catch (error) {
      setSubmitError(error);
      if (error instanceof MzsApiError && error.code === "POLICY_VERSION_CHANGED") {
        await refresh();
        setSubmitError(null);
      }
    } finally {
      submitLock.current = false;
      setSubmitting(false);
    }
  };

  const close = () => {
    if (submitLock.current) return;
    setSubmitError(null);
    setVerification(undefined);
    onOpenChange(false);
  };
  const previewError = policyQuery.error ?? current?.error;
  const error = previewError ?? (versionMismatch ? t("error.POLICY_VERSION_CHANGED") : submitError);
  const loading = policyQuery.isLoading || refreshing || (canPreview && !current);
  const eligibleLabel = isZh ? "本次可处理" : "Eligible for this run";

  return (
    <>
      {holder}
      <Modal
        title={single ? (isZh ? "AI 预标注当前任务" : "AI prelabel current task") : t("prelabel.title")}
        open={open}
        onCancel={close}
        onOk={start}
        okText={t("prelabel.submit")}
        cancelText={t("common.cancel")}
        okButtonProps={
          { disabled: !canSubmit, "data-testid": "mzs-prelabel-submit" } as React.ComponentProps<typeof Button>
        }
        cancelButtonProps={{ disabled: submitting }}
        confirmLoading={submitting}
        closable={!submitting}
        keyboard={!submitting}
        maskClosable={false}
        zIndex={2001}
      >
        <Flex vertical gap={16} data-testid="mzs-prelabel-modal">
          <Typography.Text type="secondary">
            {single ? `${projectTitle} · #${taskId}` : t("prelabel.description", { project: projectTitle })}
          </Typography.Text>
          <Card size="small">
            <Descriptions
              column={1}
              size="small"
              items={[
                { key: "model", label: t("prelabel.model"), children: counts?.model_version ?? "—" },
                {
                  key: "policy",
                  label: t("prelabel.policy"),
                  children: policy
                    ? t("prelabel.policyValue", {
                        display: policy.display_threshold,
                        auto: t(policy.auto_accept ? "prelabel.autoOn" : "prelabel.autoOff"),
                      })
                    : "—",
                },
                {
                  key: "eligible",
                  label: eligibleLabel,
                  children: (
                    <strong aria-live="polite" data-testid="mzs-prelabel-eligible">
                      {counts?.eligible ?? "—"}
                    </strong>
                  ),
                },
                ...(!single && counts
                  ? COUNT_KEYS.map((name) => ({
                      key: name,
                      label: t(`prelabel.count.${name}`),
                      children: counts[name],
                    }))
                  : []),
              ]}
            />
          </Card>
          {!single && (
            <Flex vertical gap={8}>
              <Typography.Text strong>{t("prelabel.scope")}</Typography.Text>
              <Radio.Group
                aria-label={t("prelabel.scope")}
                value={scope}
                disabled={submitting}
                onChange={(event) => {
                  setSubmitError(null);
                  setBatchScope(event.target.value);
                }}
              >
                <Flex vertical gap={8}>
                  {SCOPES.map((item) => (
                    <Radio key={item} value={item} data-testid={`mzs-prelabel-scope-${item}`}>
                      <Flex vertical>
                        <span>{t(`prelabel.scope.${item}`)}</span>
                        <Typography.Text type="secondary">{t(`prelabel.scope.${item}.hint`)}</Typography.Text>
                      </Flex>
                    </Radio>
                  ))}
                </Flex>
              </Radio.Group>
              {selectedEmpty && <Alert type="warning" message={t("prelabel.selectedEmpty")} />}
            </Flex>
          )}
          <Flex justify="space-between" align="start" gap={16}>
            <Flex vertical gap={4}>
              <Typography.Text strong>{t("prelabel.overwrite")}</Typography.Text>
              <Typography.Text type="secondary">{t("prelabel.overwrite.hint")}</Typography.Text>
            </Flex>
            <Switch
              aria-label={t("prelabel.overwrite")}
              data-testid="mzs-prelabel-overwrite"
              checked={overwrite}
              disabled={single || submitting}
              onChange={(checked) => {
                setSubmitError(null);
                setBatchOverwrite(checked);
              }}
            />
          </Flex>
          {policy?.enabled === false && <Alert showIcon type="info" message={t("prelabel.disabled")} />}
          {counts?.eligible === 0 && (
            <Alert
              showIcon
              type="info"
              message={isZh ? "当前范围内没有可预标注的任务。" : "No eligible tasks in this scope."}
            />
          )}
          {loading && (
            <Flex gap={8} role="status">
              <Spin size="small" />
              {t("common.loading")}
            </Flex>
          )}
          {!!error && (
            <Alert
              showIcon
              type="error"
              data-testid="mzs-prelabel-error"
              message={typeof error === "string" ? error : errorMessage(error)}
              action={
                (previewError || versionMismatch) && !loading ? (
                  <Button size="small" onClick={refresh}>
                    {t("common.retry")}
                  </Button>
                ) : undefined
              }
            />
          )}
        </Flex>
      </Modal>
    </>
  );
};
