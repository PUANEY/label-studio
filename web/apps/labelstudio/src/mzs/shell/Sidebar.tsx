/**
 * 左侧导航：品牌、目录/页面树、收起菜单、mock 场景切换。
 * 菜单项来自 /me/access 的 menu_tree（服务端只下发可见项）；未接通路由渲染为禁用项，不产生死链。
 */

import { useEffect, useMemo, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { Button, Tooltip } from "@humansignal/ui";
import { CaretDownIcon, CaretRightIcon, SidebarSimpleIcon } from "@phosphor-icons/react";
import { useAccess, useMzsMode } from "../api/hooks";
import { pickTitle, useI18n } from "../i18n";
import {
  buildSidebarTree,
  getMenuIcon,
  getRoutePath,
  isPathActive,
  isNavigable,
  isRouteAvailable,
  type MenuTreeNode,
} from "./menu";
import { MockPanel } from "./MockPanel";

const COLLAPSED_KEY = "mzs.sidebar.collapsed";
const GROUPS_KEY = "mzs.sidebar.groups";

const readCollapsed = (): boolean => {
  try {
    return window.localStorage.getItem(COLLAPSED_KEY) === "true";
  } catch {
    return false;
  }
};

const readGroups = (): Record<string, boolean> => {
  try {
    const raw = window.localStorage.getItem(GROUPS_KEY);
    return raw ? (JSON.parse(raw) as Record<string, boolean>) : {};
  } catch {
    return {};
  }
};

export const useSidebarCollapsed = () => {
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const toggle = () => {
    setCollapsed((current) => {
      const next = !current;
      try {
        window.localStorage.setItem(COLLAPSED_KEY, String(next));
      } catch {
        /* ignore */
      }
      return next;
    });
  };
  return { collapsed, toggle };
};

interface SidebarProps {
  collapsed: boolean;
  onToggleCollapsed: () => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

export const Sidebar = ({ collapsed, onToggleCollapsed, mobileOpen, onCloseMobile }: SidebarProps) => {
  const { t } = useI18n();
  const location = useLocation();
  const { data: access, isLoading, isError, refetch } = useAccess();
  const { isMock } = useMzsMode();
  const [openGroups, setOpenGroups] = useState<Record<string, boolean>>(readGroups);

  const tree = useMemo(() => buildSidebarTree(access?.menu_tree ?? []).filter(isNavigable), [access]);
  const onHome = location.pathname === "/";
  const [homeGroups, setHomeGroups] = useState<Record<string, boolean>>({});
  useEffect(() => {
    if (onHome) setHomeGroups({});
  }, [onHome]);
  const flatPages = useMemo(
    () => tree.flatMap((node) => (node.type === "page" ? [node] : node.children.filter(isNavigable))),
    [tree],
  );

  // 当前路径所在的目录自动展开。
  useEffect(() => {
    setOpenGroups((current) => {
      const next = { ...current };
      let changed = false;
      for (const node of tree) {
        if (node.type !== "directory") continue;
        const hasActive = node.children.some((child) => {
          const path = getRoutePath(child);
          return path ? isPathActive(location.pathname, path) : false;
        });
        if (hasActive && next[String(node.id)] !== true) {
          next[String(node.id)] = true;
          changed = true;
        }
      }
      if (changed) {
        try {
          window.localStorage.setItem(GROUPS_KEY, JSON.stringify(next));
        } catch {
          /* ignore */
        }
      }
      return changed ? next : current;
    });
  }, [tree, location.pathname]);

  // 窄屏导航后自动关闭浮层。
  useEffect(() => {
    onCloseMobile();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.pathname]);

  const toggleGroup = (id: number) => {
    setOpenGroups((current) => {
      const next = { ...current, [String(id)]: !current[String(id)] };
      try {
        window.localStorage.setItem(GROUPS_KEY, JSON.stringify(next));
      } catch {
        /* ignore */
      }
      return next;
    });
  };

  const renderItem = (node: MenuTreeNode, depth: number) => {
    const Icon = getMenuIcon(node);
    const title = pickTitle(node);
    const path = getRoutePath(node);
    const available = isRouteAvailable(node);
    const active = path ? isPathActive(location.pathname, path) : false;
    const baseClass =
      "mzs-nav-item flex items-center w-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-border-subtle";
    const stateClass = active
      ? "bg-[var(--mzs-nav-active-bg)] text-[var(--mzs-nav-active-fg)] font-medium"
      : "text-neutral-content hover:bg-[var(--mzs-nav-hover-bg)]";
    const sizeClass = collapsed ? "mzs-nav-icon-only justify-center" : "";

    if (!path || !available) {
      return (
        <Tooltip key={node.id} title={t("shell.comingSoon")}>
          <span
            className={`${baseClass} ${sizeClass} text-neutral-content-subtlest cursor-not-allowed`}
            aria-disabled="true"
            data-depth={depth}
            data-testid={`mzs-nav-${node.key}`}
          >
            <Icon className="w-5 h-5 shrink-0" />
            {!collapsed && <span className="truncate">{title}</span>}
          </span>
        </Tooltip>
      );
    }

    return (
      <Link
        key={node.id}
        to={path}
        data-external
        aria-current={active ? "page" : undefined}
        title={collapsed ? title : undefined}
        className={`${baseClass} ${stateClass} ${sizeClass}`}
        data-depth={depth}
        data-testid={`mzs-nav-${node.key}`}
      >
        <Icon className="w-5 h-5 shrink-0" />
        {!collapsed && <span className="truncate">{title}</span>}
      </Link>
    );
  };

  const body = (
    <nav
      aria-label={t("shell.main")}
      className={`mzs-sidebar ${collapsed ? "mzs-sidebar--collapsed" : ""} flex flex-col h-full bg-[var(--mzs-sidebar-bg)] border-r border-[var(--mzs-divider)] select-none`}
      data-testid="mzs-sidebar"
    >
      <div
        className={`mzs-sidebar-brand flex items-center h-[var(--mzs-topbar-height)] shrink-0 ${collapsed ? "justify-center" : ""}`}
      >
        <span
          className="mzs-sidebar-mark bg-[var(--mzs-brand)] text-[var(--mzs-brand-ink)] flex items-center justify-center font-semibold shrink-0"
          aria-hidden="true"
        >
          数
        </span>
        {!collapsed && <span className="truncate">{t("shell.brand")}</span>}
      </div>

      <div className="mzs-sidebar-links overflow-y-auto flex flex-col">
        {isLoading ? (
          <div className="flex flex-col gap-tight p-tight" role="status">
            <span className="sr-only">{t("common.loading")}</span>
            {[0, 1, 2, 3].map((index) => (
              <span key={index} className="h-8 rounded-small bg-neutral-surface-inset animate-pulse" />
            ))}
          </div>
        ) : isError ? (
          <div className="p-tight flex flex-col gap-tight items-start">
            <span className="text-sm text-negative-content">{t("shell.menuLoadError")}</span>
            <Button size="small" look="outlined" onClick={() => refetch()}>
              {t("common.retry")}
            </Button>
          </div>
        ) : tree.length === 0 ? (
          <div className="p-tight text-sm text-neutral-content-subtler" data-testid="mzs-nav-empty">
            <p className="font-medium text-neutral-content">{t("shell.menuEmpty")}</p>
            <p className="mt-tighter">{t("shell.menuEmptyHint")}</p>
          </div>
        ) : collapsed ? (
          flatPages.map((node) => renderItem(node, 0))
        ) : (
          tree.map((node) => {
            if (node.type !== "directory") return renderItem(node, 0);
            const open = (onHome ? homeGroups : openGroups)[String(node.id)] ?? false;
            const Icon = getMenuIcon(node);
            const title = pickTitle(node);
            const hasActiveChild = node.children.some((child) => {
              const path = getRoutePath(child);
              return path ? isPathActive(location.pathname, path) : false;
            });

            return (
              <div
                key={node.id}
                className="mzs-sidebar-group"
                data-group={node.key}
                data-active={hasActiveChild || undefined}
              >
                <Button
                  type="button"
                  variant="neutral"
                  look="ghost"
                  align="left"
                  className="mzs-nav-item flex items-center w-full hover:bg-[var(--mzs-nav-hover-bg)]"
                  aria-expanded={open}
                  data-depth={0}
                  data-active={hasActiveChild || undefined}
                  data-open={open || undefined}
                  onClick={() =>
                    onHome ? setHomeGroups((groups) => ({ ...groups, [node.id]: !open })) : toggleGroup(node.id)
                  }
                  data-testid={`mzs-nav-group-${node.key}`}
                >
                  <Icon className="w-5 h-5 shrink-0" />
                  <span className="flex-1 text-left truncate">{title}</span>
                  {open ? <CaretDownIcon className="w-4 h-4" /> : <CaretRightIcon className="w-4 h-4" />}
                </Button>
                {open && node.children.filter(isNavigable).map((child) => renderItem(child, 1))}
              </div>
            );
          })
        )}
      </div>

      <div className="mzs-sidebar-footer shrink-0 border-t border-[var(--mzs-divider)] flex flex-col">
        {isMock && !collapsed && <MockPanel />}
        <Button
          look="ghost"
          variant="neutral"
          align="left"
          className={`w-full h-12 px-tight text-sm font-normal ${collapsed ? "justify-center px-0" : "justify-start"}`}
          onClick={onToggleCollapsed}
          aria-label={collapsed ? t("shell.expandMenu") : t("shell.collapseMenu")}
          data-testid="mzs-sidebar-toggle"
        >
          <span className="flex items-center justify-center gap-tight w-full">
            <SidebarSimpleIcon className="w-5 h-5 shrink-0" aria-hidden="true" />
            {!collapsed && <span className="flex-1 text-left truncate">{t("shell.collapseMenu")}</span>}
          </span>
        </Button>
      </div>
    </nav>
  );

  return (
    <>
      {mobileOpen && (
        <div
          className="lg:hidden fixed inset-0 z-40 bg-black/40"
          aria-hidden="true"
          onClick={onCloseMobile}
          data-testid="mzs-sidebar-backdrop"
        />
      )}
      <aside
        className={`shrink-0 h-screen transition-[width] duration-150 ${
          collapsed ? "w-[var(--mzs-sidebar-collapsed-width)]" : "w-[var(--mzs-sidebar-width)]"
        } ${mobileOpen ? "block fixed inset-y-0 left-0 z-50 max-w-[80vw]" : "hidden lg:block lg:sticky lg:top-0"}`}
      >
        <div className="mzs-sidebar-shell">{body}</div>
      </aside>
    </>
  );
};
