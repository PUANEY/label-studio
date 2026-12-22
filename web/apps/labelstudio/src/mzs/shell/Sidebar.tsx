import { Button, Layout, Menu, Skeleton, type MenuProps } from "antd5";
import { MenuFoldOutlined, MenuUnfoldOutlined } from "ant-design-icons5";
import { useEffect, useMemo, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useAccess, useMzsMode } from "../api/hooks";
import { pickTitle, useI18n } from "../i18n";
import {
  buildSidebarTree,
  getMenuIcon,
  getRoutePath,
  isNavigable,
  isPathActive,
  isRouteAvailable,
  type MenuTreeNode,
} from "./menu";
import { MockPanel } from "./MockPanel";
import styles from "./shell.module.css";

const COLLAPSED_KEY = "mzs.sidebar.collapsed";
const GROUPS_KEY = "mzs.sidebar.groups";

const readCollapsed = () => {
  try {
    return window.localStorage.getItem(COLLAPSED_KEY) === "true";
  } catch {
    return false;
  }
};

const readOpenKeys = (): string[] => {
  try {
    const raw = window.localStorage.getItem(GROUPS_KEY);
    const groups = raw ? JSON.parse(raw) : {};
    return Object.keys(groups).filter((key) => groups[key] === true);
  } catch {
    return [];
  }
};

const persistOpenKeys = (keys: string[]) => {
  try {
    window.localStorage.setItem(GROUPS_KEY, JSON.stringify(Object.fromEntries(keys.map((key) => [key, true]))));
  } catch {
    // Navigation remains available when storage is disabled.
  }
};

export const useSidebarCollapsed = () => {
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const toggle = () => {
    const next = !collapsed;
    try {
      window.localStorage.setItem(COLLAPSED_KEY, String(next));
    } catch {
      // Keep the in-memory preference.
    }
    setCollapsed(next);
  };
  return { collapsed, toggle };
};

interface SidebarProps {
  collapsed: boolean;
  onToggleCollapsed: () => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

const flattenPages = (nodes: MenuTreeNode[]): MenuTreeNode[] =>
  nodes.filter(isNavigable).flatMap((node) => (node.type === "page" ? [node] : flattenPages(node.children)));

export const Sidebar = ({ collapsed, onToggleCollapsed, mobileOpen, onCloseMobile }: SidebarProps) => {
  const { t } = useI18n();
  const { pathname } = useLocation();
  const { data, isLoading, isError, refetch } = useAccess({ refetchInterval: 30_000, refetchOnWindowFocus: "always" });
  const access = isError ? undefined : data;
  const { isMock } = useMzsMode();
  const [openKeys, setOpenKeys] = useState(readOpenKeys);
  const [homeOpenKeys, setHomeOpenKeys] = useState<string[]>([]);
  const tree = useMemo(() => buildSidebarTree(access?.menu_tree ?? []).filter(isNavigable), [access]);
  const pages = useMemo(() => flattenPages(tree), [tree]);
  const selectedKeys = pages.flatMap((node) => {
    const path = getRoutePath(node);
    return path && isPathActive(pathname, path) ? [String(node.id)] : [];
  });
  const onHome = pathname === "/";
  const compact = collapsed && !mobileOpen;

  useEffect(() => {
    if (onHome) setHomeOpenKeys([]);
  }, [onHome]);

  useEffect(() => {
    const activeGroupKeys = (nodes: MenuTreeNode[]): string[] =>
      nodes.flatMap((node) => {
        if (node.type !== "directory") return [];
        const active = flattenPages(node.children).some((child) => {
          const path = getRoutePath(child);
          return path && isPathActive(pathname, path);
        });
        return active ? [String(node.id), ...activeGroupKeys(node.children)] : [];
      });
    const activeKeys = activeGroupKeys(tree);
    if (!activeKeys.length) return;
    setOpenKeys((current) => {
      const next = [...new Set([...current, ...activeKeys])];
      if (next.length === current.length) return current;
      persistOpenKeys(next);
      return next;
    });
  }, [tree, pathname]);

  const updateGroups = (keys: string[]) => {
    if (compact) return;
    if (onHome) setHomeOpenKeys(keys);
    else {
      setOpenKeys(keys);
      persistOpenKeys(keys);
    }
  };

  const toItem = (node: MenuTreeNode, depth = 0): NonNullable<MenuProps["items"]>[number] => {
    const key = String(node.id);
    const Icon = getMenuIcon(node);
    const title = pickTitle(node);
    const icon = <Icon className={styles.navIcon} />;
    if (node.type === "directory") {
      return {
        key,
        icon,
        label: <span data-testid={`mzs-nav-group-${node.key}`}>{title}</span>,
        children: node.children.filter(isNavigable).map((child) => toItem(child, depth + 1)),
      };
    }
    const path = getRoutePath(node);
    const available = isRouteAvailable(node) && Boolean(path);
    const itemTestId = `mzs-nav-${node.key}`;
    return {
      key,
      icon,
      title: available ? title : `${title} · ${t("shell.comingSoon")}`,
      disabled: !available,
      label:
        available && path ? (
          <Link
            to={path}
            data-external
            aria-current={selectedKeys.includes(key) ? "page" : undefined}
            data-depth={depth}
            data-testid={itemTestId}
            onClick={onCloseMobile}
          >
            {title}
          </Link>
        ) : (
          <span data-testid={itemTestId} aria-disabled="true">
            {title}
          </span>
        ),
    };
  };

  return (
    <>
      {mobileOpen && (
        <Button
          type="text"
          className={styles.backdrop}
          aria-label={t("common.close")}
          onClick={onCloseMobile}
          data-testid="mzs-sidebar-backdrop"
        />
      )}
      <Layout.Sider
        className={`${styles.sider} ${mobileOpen ? styles.mobileOpen : ""}`}
        width={248}
        collapsedWidth={64}
        collapsed={compact}
        trigger={null}
        theme="light"
      >
        <nav aria-label={t("shell.main")} data-testid="mzs-sidebar" className={styles.nav}>
          <div className={`${styles.brand} ${compact ? styles.compactBrand : ""}`}>
            <span className={styles.brandMark} aria-hidden="true">
              数
            </span>
            {!compact && <span>{t("shell.brand")}</span>}
          </div>
          <div className={styles.navScroll}>
            {isLoading ? (
              <div className={styles.navNotice} role="status" aria-label={t("common.loading")}>
                <Skeleton title={false} active paragraph={{ rows: 4 }} />
              </div>
            ) : isError ? (
              <div className={styles.navNotice} role="alert">
                <p>{t("shell.menuLoadError")}</p>
                <Button size="small" onClick={() => refetch()}>
                  {t("common.retry")}
                </Button>
              </div>
            ) : tree.length === 0 ? (
              <div className={styles.navNotice} data-testid="mzs-nav-empty">
                <strong>{t("shell.menuEmpty")}</strong>
                <p>{t("shell.menuEmptyHint")}</p>
              </div>
            ) : (
              <Menu
                className={styles.menu}
                mode="inline"
                inlineCollapsed={compact}
                inlineIndent={24}
                selectedKeys={selectedKeys}
                openKeys={compact ? [] : onHome ? homeOpenKeys : openKeys}
                onOpenChange={updateGroups}
                items={(compact ? pages : tree).map((node) => toItem(node))}
              />
            )}
          </div>
          <div className={styles.navFooter}>
            {isMock && !compact && <MockPanel />}
            <Button
              type="text"
              className={styles.collapseButton}
              icon={compact ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
              onClick={mobileOpen ? onCloseMobile : onToggleCollapsed}
              aria-label={mobileOpen ? t("common.close") : compact ? t("shell.expandMenu") : t("shell.collapseMenu")}
              data-testid="mzs-sidebar-toggle"
            >
              {!compact && (mobileOpen ? t("common.close") : t("shell.collapseMenu"))}
            </Button>
          </div>
        </nav>
      </Layout.Sider>
    </>
  );
};
