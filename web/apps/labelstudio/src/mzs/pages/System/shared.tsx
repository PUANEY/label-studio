/**
 * 系统管理页共用件：页头、筛选栏、表格底部分页、行内文字按钮。
 * 表格统一用 DataTable；分页与每页条数用 DS 控件，样式对照截图 10–13。
 */

import { useUpdatePageTitle } from "@humansignal/core";
import type { ReactNode } from "react";
import { Button, Card, Select, Typography } from "@humansignal/ui";
import { CaretLeftIcon, CaretRightIcon } from "@phosphor-icons/react";
import { useI18n } from "../../i18n";

export const SystemPageLayout = ({
  title,
  actions,
  filters,
  children,
  footer,
}: {
  title: string;
  actions?: ReactNode;
  filters?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
}) => {
  useUpdatePageTitle(title);
  return (
    <div className="mzs-page-layout mzs-page-frame flex flex-col gap-wide p-wide" data-testid="mzs-system-page">
      <div className="flex flex-wrap items-center justify-between gap-tight">
        <Typography variant="headline" size="small" className="text-xl font-semibold">
          {title}
        </Typography>
        {actions}
      </div>
      <Card size="compact" className="mzs-content-card flex flex-col gap-wide">
        {filters && <div className="mzs-page-filters flex flex-wrap items-center gap-tight">{filters}</div>}
        {children}
        {footer}
      </Card>
    </div>
  );
};

export const TableFooter = ({
  total,
  page,
  pageSize,
  onPageChange,
  onPageSizeChange,
}: {
  total: number;
  page: number;
  pageSize: number;
  onPageChange: (page: number) => void;
  onPageSizeChange: (pageSize: number) => void;
}) => {
  const { t } = useI18n();
  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <div className="flex flex-wrap items-center justify-end gap-tight pt-tight" data-testid="mzs-table-footer">
      <span className="text-sm text-neutral-content-subtle">{t("common.total", { n: total })}</span>
      <Button
        size="small"
        look="outlined"
        variant="neutral"
        aria-label="previous page"
        disabled={page <= 1}
        onClick={() => onPageChange(page - 1)}
        leading={<CaretLeftIcon />}
        data-testid="mzs-page-prev"
      />
      <span className="min-w-[32px] text-center text-sm tabular-nums" aria-current="page">
        {page}
      </span>
      <Button
        size="small"
        look="outlined"
        variant="neutral"
        aria-label="next page"
        disabled={page >= totalPages}
        onClick={() => onPageChange(page + 1)}
        leading={<CaretRightIcon />}
        data-testid="mzs-page-next"
      />
      <Select
        size="small"
        value={pageSize}
        options={[...new Set([10, 20, 30, 50, 100, pageSize])]
          .sort((a, b) => a - b)
          .map((value) => ({ value, label: t("common.pageSize", { n: value }) }))}
        onChange={(value: number) => onPageSizeChange(Number(value))}
        dataTestid="mzs-page-size"
        aria-label="page size"
      />
    </div>
  );
};

/** 行内文字操作（编辑 / 删除 / 分配权限）。 */
export const RowAction = ({
  children,
  onClick,
  disabled,
  danger,
  testId,
}: {
  children: ReactNode;
  onClick: () => void;
  disabled?: boolean;
  danger?: boolean;
  testId?: string;
}) => (
  <Button
    size="small"
    look="ghost"
    variant={danger ? "negative" : "primary"}
    className="px-tightest h-6"
    onClick={onClick}
    disabled={disabled}
    data-testid={testId}
  >
    {children}
  </Button>
);

export const CodeChip = ({ children }: { children: ReactNode }) => (
  <code className="rounded-small bg-neutral-surface-inset px-tightest py-tightest text-xs text-neutral-content-subtle">
    {children}
  </code>
);
