/**
 * 顶栏：窄屏导航开关、面包屑、页面上下文操作、任务中心入口、账号菜单。
 */

import { Button, Dropdown, Tooltip } from "@humansignal/ui";
import { BellIcon, ListIcon } from "@phosphor-icons/react";
import { Breadcrumbs } from "../../components/Breadcrumbs/Breadcrumbs";
import { TaskCenterPanel, useActiveJobCount } from "../components/TaskCenter/TaskCenterPanel";
import { usePermissions } from "../api/hooks";
import { useI18n } from "../i18n";
import type { ComponentType } from "react";
import * as RoutesProviderModule from "../../providers/RoutesProvider";
import { AccountMenu } from "./AccountMenu";

/** RoutesProvider 是 JSX 模块，TS 侧只有部分声明；这里按运行时导出取用。 */
const useContextComponent = (
  RoutesProviderModule as unknown as {
    useContextComponent: () => {
      ContextComponent: ComponentType<Record<string, unknown>> | null;
      contextProps: Record<string, unknown> | null;
    };
  }
).useContextComponent;

interface TopBarProps {
  onOpenMobileNav: () => void;
}

export const TopBar = ({ onOpenMobileNav }: TopBarProps) => {
  const { t } = useI18n();
  const { has } = usePermissions();
  const { count: activeCount } = useActiveJobCount(has("jobs.view"));
  const { ContextComponent, contextProps } = useContextComponent();

  return (
    <header
      className="sticky top-0 z-30 flex items-center gap-tight h-[var(--mzs-topbar-height)] px-wide text-base text-[var(--mzs-ink)] bg-[var(--mzs-topbar-bg)] border-b border-[var(--mzs-divider)]"
      data-testid="mzs-topbar"
    >
      <div className="lg:hidden">
        <Button
          variant="neutral"
          look="ghost"
          size="small"
          aria-label={t("shell.openMenu")}
          onClick={onOpenMobileNav}
          leading={<ListIcon className="w-5 h-5" />}
          data-testid="mzs-mobile-nav-trigger"
        />
      </div>

      <div className="flex-1 min-w-0 flex items-center">
        <Breadcrumbs />
      </div>

      <div className="flex items-center gap-tight shrink-0">
        {ContextComponent && (
          <div className="hidden sm:flex items-center gap-tight" data-testid="mzs-context-slot">
            <ContextComponent {...(contextProps ?? {})} />
          </div>
        )}

        {has("jobs.view") && (
          <Dropdown.Trigger alignment="bottom-right" content={<TaskCenterPanel />}>
            <div className="relative">
              <Tooltip title={t("shell.taskCenter")}>
                <Button
                  variant="neutral"
                  look="ghost"
                  size="small"
                  aria-label={t("shell.taskCenter")}
                  leading={<BellIcon className="w-6 h-6" />}
                  data-testid="mzs-task-center-trigger"
                />
              </Tooltip>
              {activeCount > 0 && (
                <span
                  className="absolute -top-tightest -right-tightest min-w-[16px] h-4 px-1 rounded-full bg-[var(--mzs-brand)] text-[var(--mzs-brand-ink)] text-[10px] leading-4 text-center"
                  data-testid="mzs-task-center-badge"
                >
                  {activeCount}
                </span>
              )}
            </div>
          </Dropdown.Trigger>
        )}

        <AccountMenu />
      </div>
    </header>
  );
};
