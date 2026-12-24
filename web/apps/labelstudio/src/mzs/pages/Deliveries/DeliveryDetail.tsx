import { Alert, Button, Descriptions, Space, Spin, Typography } from "antd5";
import { useEffect, useRef } from "react";
import { useDelivery, useJob, useJobAction } from "../../api/hooks";
import { useErrorMessage } from "../../components/StateViews";
import { formatBytes, formatDateTime, translateErrorCode, useI18n } from "../../i18n";
import type { Delivery } from "../../types";
import { PageDrawer, StatusTag } from "../../ui";
import styles from "./DeliveryCenterPage.module.css";
import { activeDelivery, deliveryStatusTone, DownloadLink, STATE_LABEL } from "./deliveryStatus";

interface Props {
  id: string;
  canDownload: boolean;
  canManage: boolean;
  projectLabel: (id: number) => string;
  onClose: () => void;
  onDelete: (item: Delivery) => void;
  onUpdate: () => unknown;
  returnLabel?: string;
}

export function DeliveryDetail({
  id,
  canDownload,
  canManage,
  projectLabel,
  onClose,
  onDelete,
  onUpdate,
  returnLabel,
}: Props) {
  const { t } = useI18n();
  const errorMessage = useErrorMessage();
  const deliveryQuery = useDelivery(id);
  const delivery = deliveryQuery.isError ? undefined : deliveryQuery.data;
  const jobQuery = useJob(delivery?.job_id);
  const job = jobQuery.isError ? undefined : jobQuery.data;
  const jobAction = useJobAction();
  const refetchDelivery = deliveryQuery.refetch;
  const onUpdateRef = useRef(onUpdate);
  onUpdateRef.current = onUpdate;
  const lastObserved = useRef<number>();
  const deliveryState = delivery?.status;
  const jobState = job?.state;
  const jobVersion = job?.version;
  useEffect(() => {
    if (jobVersion === undefined || jobVersion === lastObserved.current) return;
    const shouldRefresh = lastObserved.current !== undefined || jobState !== deliveryState;
    lastObserved.current = jobVersion;
    if (shouldRefresh) {
      void refetchDelivery();
      onUpdateRef.current();
    }
  }, [refetchDelivery, jobVersion, jobState, deliveryState]);

  useEffect(() => {
    // Some delivery viewers cannot see Jobs. Keep their delivery status current via its own endpoint.
    if (!jobQuery.isError || !deliveryState || !activeDelivery(deliveryState)) return;
    const timer = window.setInterval(() => {
      if (!document.hidden) void refetchDelivery();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [jobQuery.isError, deliveryState, refetchDelivery]);

  const doAction = async (action: "cancel" | "retry") => {
    if (!canManage || !job?.allowed_actions.includes(action) || jobAction.isLoading) return;
    try {
      await jobAction.mutateAsync({ id: job.id, version: job.version, action });
    } catch {
      // The mutation exposes the server error below. Refresh optimistic concurrency state.
    }
    await Promise.all([refetchDelivery(), jobQuery.refetch()]);
    onUpdate();
  };

  return (
    <PageDrawer
      open
      title={t("deliveries.detailTitle")}
      onClose={onClose}
      width="min(560px, 100vw)"
      footer={
        <Button onClick={onClose} data-testid="mzs-delivery-detail-close">
          {returnLabel ?? t("common.close")}
        </Button>
      }
    >
      <div data-testid="mzs-delivery-detail-modal" className={styles.detail}>
        {deliveryQuery.isLoading && <Spin />}
        {deliveryQuery.isError && (
          <Alert
            type="error"
            showIcon
            message={errorMessage(deliveryQuery.error)}
            action={<Button onClick={() => refetchDelivery()}>{t("common.retry")}</Button>}
          />
        )}
        {delivery && (
          <>
            <Typography.Title level={4} className={styles.detailTitle}>
              {delivery.name}
            </Typography.Title>
            <Space wrap>
              <StatusTag tone={deliveryStatusTone(delivery.status)}>{t(STATE_LABEL[delivery.status])}</StatusTag>
              {canManage &&
                (["cancel", "retry"] as const)
                  .filter((action) => job?.allowed_actions.includes(action))
                  .map((action) => (
                    <Button
                      key={action}
                      size="small"
                      loading={jobAction.isLoading}
                      onClick={() => doAction(action)}
                      data-testid={`mzs-delivery-${action}-${delivery.number}`}
                    >
                      {t(`deliveries.${action}`)}
                    </Button>
                  ))}
              {canManage && !activeDelivery(job?.state ?? delivery.status) && (
                <Button size="small" danger onClick={() => onDelete(delivery)}>
                  {t("common.delete")}
                </Button>
              )}
            </Space>
            {jobAction.isError && <Alert type="error" showIcon message={errorMessage(jobAction.error)} />}
            <Descriptions
              column={1}
              size="small"
              items={[
                { key: "number", label: t("deliveries.column.number"), children: delivery.number },
                { key: "project", label: t("deliveries.column.project"), children: projectLabel(delivery.project_id) },
                { key: "format", label: t("deliveries.detail.format"), children: delivery.format },
                { key: "count", label: t("deliveries.detail.count"), children: delivery.task_count },
                {
                  key: "snapshot",
                  label: t("deliveries.detail.snapshot"),
                  children: (
                    <span data-testid="mzs-delivery-snapshot">
                      {t(`deliveries.snapshot.${delivery.snapshot_status}`)}
                    </span>
                  ),
                },
                {
                  key: "captured",
                  label: t("deliveries.detail.capturedAt"),
                  children: formatDateTime(delivery.captured_at) || "—",
                },
                { key: "job", label: t("deliveries.detail.job"), children: delivery.job_id },
              ]}
            />
            {job?.error_code && (
              <Alert
                type={job.error_code === "SNAPSHOT_EXPIRED" ? "warning" : "error"}
                showIcon
                message={translateErrorCode(job.error_code, job.error_code)}
                description={t("jobs.errorCode", { code: job.error_code })}
                data-testid="mzs-delivery-error"
              />
            )}
            {delivery.snapshot_status === "expired" && (
              <Alert type="warning" showIcon message={t("deliveries.snapshotExpiredHint")} />
            )}
            {(["package", "manifest"] as const).map((kind) => {
              const meta = delivery[kind];
              if (delivery.status !== "succeeded" || !meta) return null;
              return (
                <section key={kind} className={styles.artifact}>
                  <Typography.Text strong>{t(`deliveries.detail.${kind}`)}</Typography.Text>
                  <Typography.Text type="secondary">
                    {meta.filename} · {formatBytes(meta.size_bytes)}
                  </Typography.Text>
                  <Typography.Text code className={styles.checksum}>
                    {t("deliveries.detail.sha256")} {meta.checksum.value}
                  </Typography.Text>
                  {canDownload && (
                    <DownloadLink delivery={delivery} kind={kind} testId={`mzs-delivery-detail-${kind}`} />
                  )}
                </section>
              );
            })}
          </>
        )}
      </div>
    </PageDrawer>
  );
}
