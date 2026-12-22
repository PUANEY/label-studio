import { Badge, Button, Layout, Popover } from "antd5";
import { BellOutlined, MenuOutlined } from "ant-design-icons5";
import { useEffect, useRef, useState, type ComponentType } from "react";
import { useLocation } from "react-router-dom";
import { Breadcrumbs } from "../../components/Breadcrumbs/Breadcrumbs";
import * as RoutesProviderModule from "../../providers/RoutesProvider";
import { usePermissions } from "../api/hooks";
import { TaskCenterPanel, useActiveJobCount } from "../components/TaskCenter/TaskCenterPanel";
import { useI18n } from "../i18n";
import { AccountMenu } from "./AccountMenu";
import styles from "./shell.module.css";

const useContextComponent = (
  RoutesProviderModule as unknown as {
    useContextComponent: () => {
      ContextComponent: ComponentType<Record<string, unknown>> | null;
      contextProps: Record<string, unknown> | null;
    };
  }
).useContextComponent;

export const TopBar = ({ onOpenMobileNav }: { onOpenMobileNav: () => void }) => {
  const { t } = useI18n();
  const { has } = usePermissions();
  const { count: activeCount } = useActiveJobCount(has("jobs.view"));
  const { ContextComponent, contextProps } = useContextComponent();
  const { pathname } = useLocation();
  const [tasksForPath, setTasksForPath] = useState<string>();
  const tasksOpen = tasksForPath === pathname;
  const taskButton = useRef<HTMLButtonElement>(null);
  const taskPanel = useRef<HTMLDivElement>(null);
  useEffect(() => setTasksForPath(undefined), [pathname]);
  const closeTasks = () => {
    setTasksForPath(undefined);
    taskButton.current?.focus();
  };

  return (
    <Layout.Header className={styles.topbar} data-testid="mzs-topbar">
      <div className={styles.mobileTrigger}>
        <Button
          type="text"
          aria-label={t("shell.openMenu")}
          onClick={onOpenMobileNav}
          icon={<MenuOutlined />}
          data-testid="mzs-mobile-nav-trigger"
        />
      </div>
      <div className={styles.crumbs}>
        <Breadcrumbs />
      </div>
      <div className={styles.topActions}>
        {ContextComponent && (
          <div className={styles.contextSlot} data-testid="mzs-context-slot">
            <ContextComponent {...(contextProps ?? {})} />
          </div>
        )}
        {has("jobs.view") && (
          <Popover
            placement="bottomRight"
            trigger="click"
            open={tasksOpen}
            onOpenChange={(open) => setTasksForPath(open ? pathname : undefined)}
            afterOpenChange={(open) => {
              if (open) taskPanel.current?.focus({ preventScroll: true });
            }}
            content={
              <div
                ref={taskPanel}
                tabIndex={-1}
                onKeyDown={(event) => {
                  if (event.key === "Escape" && !event.defaultPrevented) {
                    event.stopPropagation();
                    closeTasks();
                  }
                }}
              >
                <TaskCenterPanel />
              </div>
            }
            destroyOnHidden
          >
            <Button
              ref={taskButton}
              onKeyDown={(event) => {
                if (event.key === "Escape" && tasksOpen) closeTasks();
              }}
              type="text"
              aria-label={t("shell.taskCenter")}
              aria-expanded={tasksOpen}
              title={t("shell.taskCenter")}
              data-testid="mzs-task-center-trigger"
            >
              <Badge count={activeCount} size="small" overflowCount={99}>
                <BellOutlined className={styles.bell} />
                {activeCount > 0 && (
                  <span className={styles.srOnly} data-testid="mzs-task-center-badge">
                    {activeCount}
                  </span>
                )}
              </Badge>
            </Button>
          </Popover>
        )}
        <AccountMenu />
      </div>
    </Layout.Header>
  );
};
