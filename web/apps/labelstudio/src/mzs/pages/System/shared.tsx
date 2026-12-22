import { useUpdatePageTitle } from "@humansignal/core";
import { Button as LegacyButton, Select as LegacySelect } from "@humansignal/ui";
import { CaretLeftIcon, CaretRightIcon } from "@phosphor-icons/react";
import { Button, Card, Flex, Typography } from "antd5";
import type { ReactNode } from "react";
import { useI18n } from "../../i18n";
import { FilterBar, PageHeader } from "../../ui";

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
    <Flex vertical gap={24} className="mzs-page-layout mzs-page-frame p-wide" data-testid="mzs-system-page">
      <PageHeader title={title} actions={actions} />
      <Card>
        <Flex vertical gap={16}>
          {filters && <FilterBar label={title}>{filters}</FilterBar>}
          {children}
          {footer}
        </Flex>
      </Card>
    </Flex>
  );
};

// The existing project and delivery pages share these pagination controls.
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
      <LegacyButton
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
      <LegacyButton
        size="small"
        look="outlined"
        variant="neutral"
        aria-label="next page"
        disabled={page >= totalPages}
        onClick={() => onPageChange(page + 1)}
        leading={<CaretRightIcon />}
        data-testid="mzs-page-next"
      />
      <LegacySelect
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
  <Button size="small" type="link" onClick={onClick} disabled={disabled} danger={danger} data-testid={testId}>
    {children}
  </Button>
);

export const CodeChip = ({ children }: { children: ReactNode }) => <Typography.Text code>{children}</Typography.Text>;
