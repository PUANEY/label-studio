/**
 * 定开域 i18n：字典与格式化在此，locale 运行时复用 `@humansignal/core/lib/i18n`，
 * 让原生 DM / 编辑器与定开页面共用同一份 locale（方案 A）。
 */

import { useCallback, useSyncExternalStore } from "react";
import { translateErrorCode as coreTranslateErrorCode } from "@humansignal/core/lib/i18n/errors";
import {
  getLocale as getCoreLocale,
  readLocaleSnapshot as readCoreSnapshot,
  registerStrings,
  setLocale as setCoreLocale,
  subscribeLocale as subscribeCoreLocale,
  t as coreT,
  type Locale,
} from "@humansignal/core/lib/i18n";
import { dictionaries, type I18nKey } from "./dictionary";

export type { I18nKey };
export type { Locale } from "@humansignal/core/lib/i18n";

// 定开字典以 `mzs.` 前缀注册，避免与原生模块的 key 冲突。
const MZS_PREFIX = "mzs.";

const mzsStrings = Object.fromEntries(
  Object.entries(dictionaries["zh-CN"]).map(([key, zh]) => [
    `${MZS_PREFIX}${key}`,
    { "zh-CN": zh, "en-US": dictionaries["en-US"][key as I18nKey] ?? zh },
  ]),
);

registerStrings(mzsStrings);

export const readLocaleSnapshot = readCoreSnapshot;
export const getLocale = getCoreLocale;
export const setLocale = setCoreLocale;
export const subscribeLocale = subscribeCoreLocale;

export type TranslateVars = Record<string, string | number>;

/** 定开字典的 key 不带前缀；原生模块请直接用 core 的 `t()`。 */
export const t = (key: I18nKey, vars?: TranslateVars): string => coreT(`${MZS_PREFIX}${key}`, vars);

/** 稳定错误码 → 本地化文案；未知 code 回落到服务端 message。字典以 core 为准（方案 D）。 */
export const translateErrorCode = (code: string | undefined, fallback: string): string =>
  coreTranslateErrorCode(code, fallback);

export const useI18n = () => {
  const current = useSyncExternalStore(subscribeCoreLocale, getCoreLocale, getCoreLocale);
  const translate = useCallback((key: I18nKey, vars?: TranslateVars) => t(key, vars), [current]);

  return { locale: current, t: translate, setLocale: setCoreLocale, isZh: current === "zh-CN" };
};

/** 菜单/项目等业务对象的双语字段。 */
export const pickTitle = (item: { title_zh?: string; title_en?: string }, current: Locale = getCoreLocale()): string =>
  (current === "zh-CN" ? item.title_zh : item.title_en) || item.title_zh || item.title_en || "";

const dateTimeFormatters = new Map<string, Intl.DateTimeFormat>();

export const formatDateTime = (iso: string | null | undefined): string => {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;

  const activeLocale = getCoreLocale();
  let formatter = dateTimeFormatters.get(activeLocale);
  if (!formatter) {
    formatter = new Intl.DateTimeFormat(activeLocale, {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
    dateTimeFormatters.set(activeLocale, formatter);
  }
  return formatter.format(date);
};

export const formatNumber = (value: number): string => new Intl.NumberFormat(getCoreLocale()).format(value);

/** 字节数格式化；未知（null）时由调用方决定文案，不冒充 0。 */
export const formatBytes = (bytes: number): string => {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  const digits = unit === 0 ? 0 : value >= 100 ? 0 : 1;
  return `${value.toFixed(digits)} ${units[unit]}`;
};
