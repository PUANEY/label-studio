import type { ReactNode } from "react";
import { Empty, type EmptyProps, Table, type TableProps, Tag, type TagProps, Typography } from "antd5";
import styles from "./layout.module.css";

export interface PageHeaderProps {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  filters?: ReactNode;
}

export function PageHeader({ title, description, actions, filters }: PageHeaderProps) {
  const hasFilters = filters != null;
  return (
    <header
      className={hasFilters ? `${styles.header} ${styles.listHeader}` : styles.header}
      data-testid={hasFilters ? "mzs-list-header" : undefined}
    >
      <div className={styles.heading}>
        <Typography.Title level={1} className={styles.title}>
          {title}
        </Typography.Title>
        {description != null && <Typography.Text type="secondary">{description}</Typography.Text>}
      </div>
      {hasFilters && (
        <div className={styles.headerFilters} data-testid="mzs-list-filters">
          {filters}
        </div>
      )}
      {actions != null && actions !== false && (
        <div className={styles.actions} data-testid={hasFilters ? "mzs-list-actions" : undefined}>
          {actions}
        </div>
      )}
    </header>
  );
}

export interface FilterBarProps {
  label: string;
  children: ReactNode;
  actions?: ReactNode;
}

export function FilterBar({ label, children, actions }: FilterBarProps) {
  return (
    <div className={styles.filterBar} role="group" aria-label={label}>
      <div className={styles.filters}>{children}</div>
      {actions != null && <div className={styles.actions}>{actions}</div>}
    </div>
  );
}

export type DataTableProps<Row extends object> = TableProps<Row>;

export function DataTable<Row extends object>({ size = "middle", pagination = false, ...props }: DataTableProps<Row>) {
  return <Table<Row> {...props} size={size} pagination={pagination} />;
}

export type EmptyStateProps = Omit<EmptyProps, "children"> & { action?: ReactNode };

export function EmptyState({ action, image = Empty.PRESENTED_IMAGE_SIMPLE, ...props }: EmptyStateProps) {
  return (
    <Empty {...props} image={image}>
      {action}
    </Empty>
  );
}

const statusColors = {
  neutral: "default",
  processing: "processing",
  success: "success",
  warning: "warning",
  error: "error",
} as const;

export type StatusTone = keyof typeof statusColors;

export type StatusTagProps = Omit<TagProps, "children" | "color" | "closeIcon" | "closable" | "onClose"> & {
  tone?: StatusTone;
  children: ReactNode;
};

export function StatusTag({ tone = "neutral", children, ...props }: StatusTagProps) {
  return (
    <Tag {...props} color={statusColors[tone]}>
      {children}
    </Tag>
  );
}
