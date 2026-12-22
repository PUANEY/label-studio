import { Button } from "antd5";
import { useI18n, type I18nKey } from "../../i18n";
import type { Delivery, FileKind, JobState } from "../../types";
import type { StatusTone } from "../../ui";

export const STATE_LABEL: Record<JobState, I18nKey> = {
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

export const activeDelivery = (state: JobState) =>
  !["succeeded", "failed", "partial_failed", "canceled"].includes(state);

export function deliveryStatusTone(status: JobState): StatusTone {
  if (status === "succeeded") return "success";
  if (status === "failed" || status === "partial_failed") return "error";
  if (status === "running" || status === "queued") return "processing";
  if (activeDelivery(status)) return "warning";
  return "neutral";
}

export function DownloadLink({ delivery, kind, testId }: { delivery: Delivery; kind: FileKind; testId: string }) {
  const { t } = useI18n();
  const meta = delivery[kind];
  const path = `/api/mzs/v1/deliveries/${encodeURIComponent(delivery.id)}/files/${kind}`;
  if (delivery.status !== "succeeded" || !meta || meta.download_path !== path) return null;
  // Keep the browser on the delivery page even if authorization expires before download.
  return (
    <Button
      type="link"
      size="small"
      href={path}
      download={meta.filename}
      target="_blank"
      rel="noopener noreferrer"
      data-testid={testId}
    >
      {t(kind === "package" ? "deliveries.download" : "deliveries.manifest")}
    </Button>
  );
}
