/**
 * 共享 locale 运行时：定开壳、原生 DM 与编辑器共用同一份 locale 与字典。
 *
 * - locale 快照：cookie `mzs_locale` > localStorage `mzs.locale` > zh-CN（面向迈智数客户，首次访问默认中文）。
 * - 字典按 key 注册（各模块调用 `registerStrings`），`t()` 只翻译产品界面文案。
 * - 语言切换不重建任何实例：订阅者（React 组件、消息环境）原地更新。
 */

import { useCallback, useSyncExternalStore } from "react";

export type Locale = "zh-CN" | "en-US";

export interface StringEntry {
  "zh-CN": string;
  "en-US": string;
}

export type TranslateVars = Record<string, string | number>;

const STORAGE_KEY = "mzs.locale";
const COOKIE_KEY = "mzs_locale";

const dictionaries = new Map<string, StringEntry>();

/** 注册（或覆盖）一批文案。key 建议带模块前缀，例如 `dm.toolbar.order_by`。 */
export const registerStrings = (strings: Record<string, StringEntry>) => {
  for (const [key, entry] of Object.entries(strings)) dictionaries.set(key, entry);
};

export const hasString = (key: string) => dictionaries.has(key);

const isLocale = (value: unknown): value is Locale => value === "zh-CN" || value === "en-US";

const readCookie = (name: string): string | null => {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
};

const writeCookie = (name: string, value: string) => {
  // 同源首屏快照：服务端模板也会读这个 cookie，写入必须同步且兼容旧浏览器。
  // biome-ignore lint/suspicious/noDocumentCookie: 快照 cookie 需要同步写入，Cookie Store API 不可用时无法降级
  document.cookie = `${name}=${encodeURIComponent(value)}; path=/; max-age=31536000; SameSite=Lax`;
};

/** 首屏快照：cookie > localStorage > zh-CN。浏览器语言不参与首屏判断。 */
export const readLocaleSnapshot = (): Locale => {
  try {
    const fromCookie = readCookie(COOKIE_KEY);
    if (isLocale(fromCookie)) return fromCookie;
    if (typeof window !== "undefined") {
      const stored = window.localStorage.getItem(STORAGE_KEY);
      if (isLocale(stored)) return stored;
    }
  } catch {
    /* ignore */
  }
  return "zh-CN";
};

/**
 * 测试环境固定 en-US：原生 DM / 编辑器的既有单测断言的是英文文案，
 * 而 preload 写 localStorage 的时机早于部分模块加载，不能作为唯一手段。产品默认仍是 zh-CN。
 */
const IS_TEST_ENV = typeof process !== "undefined" && process.env.NODE_ENV === "test";

let locale: Locale = IS_TEST_ENV ? "en-US" : readLocaleSnapshot();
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

/** 切换语言并写入本地快照；是否同步到账户由调用方决定。 */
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

const interpolate = (template: string, vars?: TranslateVars) => {
  if (!vars) return template;
  return template.replace(/\{(\w+)\}/g, (match, name: string) => (name in vars ? String(vars[name]) : match));
};

/** 按 key 取当前语言文案；未注册时返回 key 本身（便于发现遗漏）。 */
export const t = (key: string, vars?: TranslateVars): string => {
  const entry = dictionaries.get(key);
  if (!entry) return key;
  return interpolate(entry[locale] ?? entry["zh-CN"], vars);
};

export const useI18n = () => {
  const current = useSyncExternalStore(subscribeLocale, getLocale, getLocale);
  const translate = useCallback((key: string, vars?: TranslateVars) => t(key, vars), [current]);

  return { locale: current, t: translate, setLocale, isZh: current === "zh-CN" };
};
