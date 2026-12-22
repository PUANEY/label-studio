/**
 * 全局壳：左侧导航 + 顶栏 + 内容区。
 *
 * 兼容既有页面的两个约定：
 * - `MenubarContext`（RouteWithStaticFallback 依赖 `contextIsSet/setContext`）；
 * - 页面通过 `useContextComponent()` 提供的右上角上下文操作（项目「新建」、DM 工具等）渲染在顶栏。
 */

import { MzsSlotsProvider, type MzsSlots } from "../slots";
import { Layout } from "../ui/antd";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { MenubarContext } from "../../components/Menubar/Menubar";
import { usePreferences } from "../api/hooks";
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

export const MzsShell = ({ children, slots = defaultSlots }: { children: ReactNode; slots?: Readonly<MzsSlots> }) => {
  const { t, locale } = useI18n();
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
              <MzsSlotsProvider slots={slots}>{children}</MzsSlotsProvider>
            </Layout.Content>
          </MenubarContext.Provider>
        </Layout>
      </Layout>
    </MzsAntProvider>
  );
};
