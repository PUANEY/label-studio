import { App, ConfigProvider, theme, type ThemeConfig } from "antd5";
import IconContext from "ant-design-icons5/es/components/Context";
import enUS from "antd5/locale/en_US";
import zhCN from "antd5/locale/zh_CN";
import { createContext, useCallback, useContext, useMemo, useRef, useSyncExternalStore, type ReactNode } from "react";
import styles from "./layout.module.css";

export type MzsAntMode = "light" | "dark";
export type MzsAntLocale = "zh-CN" | "en-US";

const systemQuery = "(prefers-color-scheme: dark)";
const subscribeSystem = (change: () => void) => {
  const media = window.matchMedia?.(systemQuery);
  media?.addEventListener?.("change", change);
  return () => media?.removeEventListener?.("change", change);
};
const authTheme = (): MzsAntMode => {
  const preference = document.cookie.match(/(?:^|;\s*)mzs_theme=(light|dark|system)(?:;|$)/)?.[1];
  if (preference === "system") return window.matchMedia?.(systemQuery).matches ? "dark" : "light";
  return preference === "dark" || (!preference && document.documentElement.dataset.colorScheme === "dark")
    ? "dark"
    : "light";
};
const light = (): MzsAntMode => "light";

export const getMzsAntTheme = (mode: MzsAntMode): ThemeConfig => ({
  algorithm: mode === "dark" ? theme.darkAlgorithm : theme.defaultAlgorithm,
  token: {
    colorPrimary: mode === "dark" ? "#529eee" : "#2f6fe0",
    colorBgLayout: mode === "dark" ? "#101723" : "#f4f7fc",
    borderRadius: 8,
    fontFamily: 'Figtree, Hellix, system-ui, "PingFang SC", "Microsoft YaHei", sans-serif',
    fontSize: 14,
    controlHeight: 36,
    controlHeightSM: 32,
    controlHeightLG: 40,
    paddingXS: 8,
    paddingSM: 12,
    padding: 16,
    paddingLG: 24,
    marginXS: 8,
    marginSM: 12,
    margin: 16,
    marginLG: 24,
  },
  components: {
    Card: { bodyPadding: 20, bodyPaddingSM: 20 },
    Layout: { headerHeight: 56, headerPadding: "0 24px" },
    Popover: { fontSize: 14, lineHeight: 22 / 14 },
    Menu: { itemHeight: 44, itemMarginBlock: 4, itemMarginInline: 8, itemBorderRadius: 8, iconSize: 18 },
    Table: {
      cellPaddingBlock: 12,
      cellPaddingInline: 16,
      cellPaddingBlockMD: 12,
      cellPaddingInlineMD: 16,
      cellPaddingBlockSM: 8,
      cellPaddingInlineSM: 12,
    },
  },
});

type MzsAntProviderProps = {
  themeMode?: MzsAntMode;
  locale?: MzsAntLocale;
  nonce?: string;
  children: ReactNode;
};

const OverlayRootContext = createContext<(() => HTMLElement) | undefined>(undefined);
export const useMzsOverlayContainer = () => useContext(OverlayRootContext);

export const useMzsAntApp = () => {
  const { message, notification } = App.useApp();
  return { message, notification };
};

export const MzsAntProvider = ({ themeMode, locale = "zh-CN", nonce, children }: MzsAntProviderProps) => {
  const initialTheme = useSyncExternalStore(subscribeSystem, authTheme, light);
  const config = useMemo(() => getMzsAntTheme(themeMode ?? initialTheme), [themeMode, initialTheme]);
  const root = useRef<HTMLDivElement>(null);
  const getContainer = useCallback(() => root.current ?? document.body, []);
  const getPopupContainer = useCallback(
    (trigger?: HTMLElement) =>
      trigger?.closest<HTMLElement>(".mzs-ant-modal-content, .mzs-ant-drawer-body") ?? getContainer(),
    [getContainer],
  );
  const alerts = useMemo(() => ({ getContainer }), [getContainer]);
  const csp = useMemo(() => (nonce ? { nonce } : undefined), [nonce]);

  return (
    <ConfigProvider
      prefixCls="mzs-ant"
      iconPrefixCls="mzs-anticon"
      theme={config}
      locale={locale === "zh-CN" ? zhCN : enUS}
      csp={csp}
      getPopupContainer={getPopupContainer}
    >
      <IconContext.Provider value={{ prefixCls: "mzs-anticon", csp }}>
        <OverlayRootContext.Provider value={getContainer}>
          <App component={false} message={alerts} notification={alerts}>
            <div ref={root} className={styles.overlayRoot} data-mzs-overlay-root="" />
            {children}
          </App>
        </OverlayRootContext.Provider>
      </IconContext.Provider>
    </ConfigProvider>
  );
};
