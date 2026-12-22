import type { ReactNode } from "react";
import { PageHeader, type PageHeaderProps } from "../ui";
import styles from "../ui/layout.module.css";

type PageLayoutProps = PageHeaderProps & {
  as?: "div" | "main";
  "data-testid"?: string;
  children: ReactNode;
  footer?: ReactNode;
};

export const PageLayout = ({
  as: Root = "div",
  "data-testid": testId = "mzs-page-layout",
  title,
  description,
  actions,
  filters,
  children,
  footer,
}: PageLayoutProps) => (
  <Root className={`${styles.pageStack} ${styles.listPage}`} data-testid={testId}>
    <PageHeader title={title} description={description} actions={actions} filters={filters} />
    {children}
    {footer}
  </Root>
);
