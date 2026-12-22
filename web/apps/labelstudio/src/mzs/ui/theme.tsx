import { ConfigProvider, theme, type ThemeConfig } from "antd5";
import IconContext from "ant-design-icons5/es/components/Context";
import enUS from "antd5/locale/en_US";
import zhCN from "antd5/locale/zh_CN";
import { useMemo, useSyncExternalStore, type ReactNode } from "react";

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
    Layout: { headerHeight: 64, headerPadding: "0 24px" },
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
  children: ReactNode;
};

export const MzsAntProvider = ({ themeMode, locale = "zh-CN", children }: MzsAntProviderProps) => {
  const initialTheme = useSyncExternalStore(subscribeSystem, authTheme, light);
  const config = useMemo(() => getMzsAntTheme(themeMode ?? initialTheme), [themeMode, initialTheme]);

  return (
    <ConfigProvider
      prefixCls="mzs-ant"
      iconPrefixCls="mzs-anticon"
      theme={config}
      locale={locale === "zh-CN" ? zhCN : enUS}
    >
      <IconContext.Provider value={{ prefixCls: "mzs-anticon" }}>{children}</IconContext.Provider>
    </ConfigProvider>
  );
};
