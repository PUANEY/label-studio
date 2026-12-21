/**
 * 全局壳：左侧导航 + 顶栏 + 内容区。
 *
 * 兼容既有页面的两个约定：
 * - `MenubarContext`（RouteWithStaticFallback 依赖 `contextIsSet/setContext`）；
 * - 页面通过 `useContextComponent()` 提供的右上角上下文操作（项目「新建」、DM 工具等）渲染在顶栏。
 */

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { MenubarContext } from "../../components/Menubar/Menubar";
import { usePreferences } from "../api/hooks";
import { useI18n } from "../i18n";
import { setThemePreference } from "../theme";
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

export const MzsShell = ({ children }: { children: ReactNode }) => {
  const { t } = useI18n();
  const { collapsed, toggle } = useSidebarCollapsed();
  const [mobileOpen, setMobileOpen] = useState(false);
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

  return (
    <div className="flex min-h-screen bg-[var(--mzs-page-bg)] text-neutral-content" data-testid="mzs-shell">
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
        onCloseMobile={() => setMobileOpen(false)}
      />

      <div className="flex-1 min-w-0 flex flex-col">
        <TopBar onOpenMobileNav={() => setMobileOpen(true)} />
        <MenubarContext.Provider value={providerValue}>
          <main id="mzs-main" tabIndex={-1} className="flex-1 min-w-0 focus:outline-none">
            {children}
          </main>
        </MenubarContext.Provider>
      </div>
    </div>
  );
};
