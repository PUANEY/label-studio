/**
 * 项目域的小组件：进度条与状态徽标（首页与项目列表共用同一套口径）。
 */

import { useI18n } from "../i18n";
import { StatusTag, type StatusTone } from "../ui";
import { Progress } from "../ui/antd";
import type { ProjectStatus } from "../types";

const STATUS_VARIANT: Record<ProjectStatus, StatusTone> = {
  pending: "neutral",
  in_progress: "processing",
  completed: "success",
};

export const StatusBadge = ({ status }: { status: ProjectStatus }) => {
  const { t } = useI18n();
  return <StatusTag tone={STATUS_VARIANT[status]}>{t(`project.status.${status}`)}</StatusTag>;
};

export const ProgressBar = ({ value, tone = "brand" }: { value: number; tone?: "brand" | "positive" }) => (
  <Progress
    percent={Math.min(100, Math.max(0, value))}
    showInfo={false}
    size="small"
    status={tone === "positive" ? "success" : "normal"}
  />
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
