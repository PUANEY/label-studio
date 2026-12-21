/**
 * 轻量 i18n：模块级 locale store + useSyncExternalStore。
 *
 * 首屏用同源 cookie / localStorage 快照快读（不闪回），账户偏好加载完成后再对齐；
 * 非 React 调用方（面包屑标题、document.title）也能直接用 `t()`。
 */

import { useCallback, useSyncExternalStore } from "react";
import type { Locale } from "../types";
import { dictionaries, type I18nKey } from "./dictionary";

export type { I18nKey };

const STORAGE_KEY = "mzs.locale";
const COOKIE_KEY = "mzs_locale";

const isLocale = (value: unknown): value is Locale => value === "zh-CN" || value === "en-US";

const readCookie = (name: string): string | null => {
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
};

const writeCookie = (name: string, value: string) => {
  // 同源首屏快照：服务端模板也会读这个 cookie，写入必须同步且兼容旧浏览器。
  // biome-ignore lint/suspicious/noDocumentCookie: 快照 cookie 需要同步写入，Cookie Store API 不可用时无法降级
  document.cookie = `${name}=${encodeURIComponent(value)}; path=/; max-age=31536000; SameSite=Lax`;
};

/** 首屏快照：cookie > localStorage > 浏览器语言 > zh-CN。 */
export const readLocaleSnapshot = (): Locale => {
  try {
    const fromCookie = readCookie(COOKIE_KEY);
    if (isLocale(fromCookie)) return fromCookie;
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (isLocale(stored)) return stored;
  } catch {
    /* ignore */
  }
  const language = typeof navigator === "undefined" ? "" : (navigator.language ?? "");
  return language.toLowerCase().startsWith("zh") ? "zh-CN" : "en-US";
};

let locale: Locale = typeof document === "undefined" ? "zh-CN" : readLocaleSnapshot();
const listeners = new Set<() => void>();

const applyDocumentLang = (next: Locale) => {
  if (typeof document === "undefined") return;
  document.documentElement.setAttribute("lang", next);
};

applyDocumentLang(locale);

export const getLocale = () => locale;

export const subscribeLocale = (listener: () => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

/** 切换语言并写入本地快照；是否同步到账户由调用方决定（PATCH /me/preferences）。 */
export const setLocale = (next: Locale) => {
  if (next === locale) return;
  locale = next;
  applyDocumentLang(next);
  try {
    window.localStorage.setItem(STORAGE_KEY, next);
    writeCookie(COOKIE_KEY, next);
  } catch {
    /* ignore */
  }
  for (const listener of listeners) listener();
};

export type TranslateVars = Record<string, string | number>;

export const t = (key: I18nKey, vars?: TranslateVars): string => {
  const template = dictionaries[locale][key] ?? dictionaries["zh-CN"][key] ?? key;
  if (!vars) return template;
  return template.replace(/\{(\w+)\}/g, (match, name: string) => (name in vars ? String(vars[name]) : match));
};

/** 稳定错误码 → 本地化文案；未知 code 回落到服务端 message。 */
export const translateErrorCode = (code: string | undefined, fallback: string): string => {
  if (!code) return fallback;
  const key = `error.${code}` as I18nKey;
  return key in dictionaries["zh-CN"] ? t(key) : fallback;
};

export const useI18n = () => {
  const current = useSyncExternalStore(subscribeLocale, getLocale, getLocale);
  const translate = useCallback((key: I18nKey, vars?: TranslateVars) => t(key, vars), [current]);

  return { locale: current, t: translate, setLocale, isZh: current === "zh-CN" };
};

/** 菜单/项目等业务对象的双语字段。 */
export const pickTitle = (item: { title_zh?: string; title_en?: string }, current: Locale = locale): string =>
  (current === "zh-CN" ? item.title_zh : item.title_en) || item.title_zh || item.title_en || "";

const dateTimeFormatters = new Map<string, Intl.DateTimeFormat>();

export const formatDateTime = (iso: string | null | undefined): string => {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;

  let formatter = dateTimeFormatters.get(locale);
  if (!formatter) {
    formatter = new Intl.DateTimeFormat(locale, {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
    dateTimeFormatters.set(locale, formatter);
  }
  return formatter.format(date);
};

export const formatNumber = (value: number): string => new Intl.NumberFormat(locale).format(value);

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
