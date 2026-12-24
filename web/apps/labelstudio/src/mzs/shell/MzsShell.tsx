/**
 * 全局壳：左侧导航 + 顶栏 + 内容区。
 *
 * 兼容既有页面的两个约定：
 * - `MenubarContext`（RouteWithStaticFallback 依赖 `contextIsSet/setContext`）；
 * - 页面通过 `useContextComponent()` 提供的右上角上下文操作（项目「新建」、DM 工具等）渲染在顶栏。
 */

import { MzsSlotsProvider, type MzsSlots } from "../slots";
import { Alert, Layout } from "antd5";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { MenubarContext } from "../../components/Menubar/Menubar";
import { MZS_ACCESS_DENIED_EVENT } from "../api/client";
import { mzsKeys, useAccess, usePreferences } from "../api/hooks";
import { useI18n } from "../i18n";
import { useLocation } from "react-router-dom";
import { getThemePreference, resolveTheme, setThemePreference, subscribeTheme } from "../theme";
import { MzsAntProvider } from "../ui/theme";
import styles from "./shell.module.css";
import { RouteProgress } from "./RouteProgress";
import { Sidebar, useSidebarCollapsed } from "./Sidebar";
import { TopBar } from "./TopBar";

/** 首屏用本地快照，账户偏好加载完成后对齐一次。 */
const PreferencesSync = () => {
  const { data } = usePreferences();
  const { setLocale } = useI18n();
  const applied = useRef(false);

  useEffect(() => {
    if (!data || applied.current) return;
    applied.current = true;
    setThemePreference(data.theme);
    setLocale(data.locale);
  }, [data, setLocale]);

  return null;
};

const defaultSlots: Readonly<MzsSlots> = {};

const AccessChangeNotice = () => {
  const { data, isSuccess } = useAccess();
  const { t } = useI18n();
  const previous = useRef<typeof data>();
  const [revoked, setRevoked] = useState(false);

  useEffect(() => {
    if (!isSuccess || !data) return;
    const old = previous.current;
    previous.current = data;
    if (!old) return;
    if (old.organization_id !== data.organization_id || old.user_id !== data.user_id) {
      setRevoked(false);
    } else if (old.permissions.some((permission) => !data.permissions.includes(permission))) {
      setRevoked(true);
    }
  }, [data, isSuccess]);

  return revoked ? (
    <Alert
      type="warning"
      showIcon
      closable
      onClose={() => setRevoked(false)}
      message={t("shell.accessRevoked")}
      data-testid="mzs-access-revoked"
    />
  ) : null;
};

export const MzsShell = ({ children, slots = defaultSlots }: { children: ReactNode; slots?: Readonly<MzsSlots> }) => {
  const { t, locale } = useI18n();
  const queryClient = useQueryClient();
  useEffect(() => {
    const refreshAccess = () => {
      void queryClient.invalidateQueries({ queryKey: mzsKeys.access });
    };
    window.addEventListener(MZS_ACCESS_DENIED_EVENT, refreshAccess);
    return () => window.removeEventListener(MZS_ACCESS_DENIED_EVENT, refreshAccess);
  }, [queryClient]);
  const resolved = useSyncExternalStore(
    subscribeTheme,
    () => resolveTheme(getThemePreference()),
    () => "light" as const,
  );
  const { pathname } = useLocation();
  const { collapsed, toggle } = useSidebarCollapsed();
  const [mobileOpenForPath, setMobileOpen] = useState<string>();
  const mobileOpen = mobileOpenForPath === pathname;
  useEffect(() => setMobileOpen(undefined), [pathname]);
  const [pageContext, setPageContext] = useState<{ Component: unknown; props: Record<string, unknown> }>({
    Component: null,
    props: {},
  });

  const providerValue = useMemo(
    () => ({
      PageContext: pageContext,
      setContext(ctx: unknown) {
        setTimeout(() => setPageContext((current) => ({ ...current, Component: ctx })));
      },
      setProps(props: Record<string, unknown>) {
        setTimeout(() => setPageContext((current) => ({ ...current, props })));
      },
      contextIsSet(ctx: unknown) {
        return pageContext.Component === ctx;
      },
    }),
    [pageContext],
  );

  const nonce = document.querySelector<HTMLScriptElement>("#app-settings")?.nonce;

  return (
    <MzsAntProvider themeMode={resolved} locale={locale} nonce={nonce}>
      <Layout hasSider className={styles.shell} data-testid="mzs-shell">
        <a
          href="#mzs-main"
          className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-small focus:bg-[var(--mzs-brand)] focus:px-tight focus:py-tight focus:text-[var(--mzs-brand-ink)]"
        >
          {t("shell.skipToContent")}
        </a>

        <PreferencesSync />
        <RouteProgress />

        <Sidebar
          collapsed={collapsed}
          onToggleCollapsed={toggle}
          mobileOpen={mobileOpen}
          onCloseMobile={() => setMobileOpen(undefined)}
        />

        <Layout className={styles.workspace}>
          <TopBar onOpenMobileNav={() => setMobileOpen(pathname)} />
          <MenubarContext.Provider value={providerValue}>
            <Layout.Content id="mzs-main" tabIndex={-1} className={styles.content}>
              <AccessChangeNotice />
              <MzsSlotsProvider slots={slots}>{children}</MzsSlotsProvider>
            </Layout.Content>
          </MenubarContext.Provider>
        </Layout>
      </Layout>
    </MzsAntProvider>
  );
};
