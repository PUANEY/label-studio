/**
 * 通用页面骨架：页头（标题 + 说明 + 主操作）、筛选栏、内容区、底部分页。
 * 模型仓库、交付中心共用；系统管理页保留自己的 SystemPageLayout。
 */

import type { ReactNode } from "react";
import { Card, Typography } from "@humansignal/ui";

export const PageLayout = ({
  title,
  description,
  actions,
  filters,
  children,
  footer,
}: {
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
  filters?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
}) => (
  <div className="mzs-page-layout mzs-page-frame flex flex-col gap-wide p-wide" data-testid="mzs-page-layout">
    <div className="flex flex-wrap items-start justify-between gap-tight">
      <div className="flex flex-col gap-tightest">
        <Typography variant="headline" size="small" className="text-xl font-semibold">
          {title}
        </Typography>
        {description && <p className="text-sm text-neutral-content-subtle">{description}</p>}
      </div>
      {actions}
    </div>
    <Card size="compact" className="mzs-content-card flex flex-col gap-wide">
      {filters && <div className="mzs-page-filters flex flex-wrap items-center gap-tight">{filters}</div>}
      {children}
      {footer}
    </Card>
  </div>
);
