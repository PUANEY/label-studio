/**
 * 项目域的小组件：进度条与状态徽标（首页与项目列表共用同一套口径）。
 */

import { Badge } from "@humansignal/ui";
import { useI18n, type I18nKey } from "../i18n";
import type { ProjectStatus } from "../types";

const STATUS_VARIANT: Record<ProjectStatus, "neutral" | "primary" | "positive"> = {
  pending: "neutral",
  in_progress: "primary",
  completed: "positive",
};

export const StatusBadge = ({ status }: { status: ProjectStatus }) => {
  const { t } = useI18n();
  return <Badge variant={STATUS_VARIANT[status]}>{t(`project.status.${status}` as I18nKey)}</Badge>;
};

export const ProgressBar = ({ value, tone = "brand" }: { value: number; tone?: "brand" | "positive" }) => (
  <div className="w-full h-1.5 rounded-full bg-neutral-border-subtler overflow-hidden" aria-hidden="true">
    <div
      className={`h-full rounded-full ${tone === "positive" ? "bg-positive-surface" : "bg-[var(--mzs-brand)]"}`}
      style={{ width: `${Math.min(100, Math.max(0, value))}%` }}
    />
  </div>
);

/** 进度单元格：进度条 + 已完成/总数。 */
export const ProgressCell = ({
  total,
  finished,
  status,
}: {
  total: number;
  finished: number;
  status: ProjectStatus;
}) => {
  const percent = total > 0 ? (finished / total) * 100 : 0;
  return (
    <div className="flex items-center gap-tight w-full">
      <ProgressBar value={percent} tone={status === "completed" ? "positive" : "brand"} />
      <span className="text-xs text-neutral-content-subtler tabular-nums shrink-0">
        {finished}/{total}
      </span>
    </div>
  );
};
