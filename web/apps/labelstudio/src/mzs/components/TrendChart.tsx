/**
 * 近 14 天新增任务柱状图。纯 CSS 实现，无第三方图表依赖；
 * 每根柱带 title 与 aria-label，零值日同样保留（14 个含零自然日）。
 */

import { useI18n } from "../i18n";
import type { TrendPoint } from "../types";

export const TrendChart = ({ points }: { points: TrendPoint[] }) => {
  const { t } = useI18n();
  const max = Math.max(1, ...points.map((point) => point.task_count));

  return (
    <div className="flex flex-col gap-tight" data-testid="mzs-trend-chart">
      <div className="mzs-overview-trend-plot flex items-end gap-tight pt-4" role="list" aria-label={t("home.trend")}>
        {points.map((point) => {
          const height = point.task_count === 0 ? 2 : Math.max(4, Math.round((point.task_count / max) * 85));
          return (
            <div
              key={point.date}
              role="listitem"
              className="flex-1 h-full flex flex-col justify-end items-center"
              title={t("home.trend.day", { date: point.date, n: point.task_count })}
              aria-label={t("home.trend.day", { date: point.date, n: point.task_count })}
            >
              <div
                className={`mzs-overview-trend-bar w-full rounded-t-small ${
                  point.task_count === 0 ? "bg-neutral-border-subtler" : "bg-[var(--mzs-brand)]"
                }`}
                style={{ height: `${height}%` }}
                data-testid={`mzs-trend-bar-${point.date}`}
              />
            </div>
          );
        })}
      </div>
      <div className="flex items-center gap-tight text-xs text-neutral-content-subtler" aria-hidden="true">
        {points.map((point, index) => (
          <span key={point.date} className="flex-1 text-center whitespace-nowrap overflow-visible">
            {index % 3 === 0 || index === points.length - 1 ? point.date.slice(5) : ""}
          </span>
        ))}
      </div>
    </div>
  );
};
