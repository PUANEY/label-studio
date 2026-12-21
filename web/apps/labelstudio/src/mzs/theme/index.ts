/**
 * 主题偏好（light / dark / system）。
 *
 * 复用既有的 `preferred-color-scheme` 本地键与 `data-color-scheme` 根属性，
 * 因此 DM、编辑器、弹层等既有组件继续读到同一份状态；额外写一份 `mzs_theme` cookie 作为同源首屏快照。
 */

import { useCallback, useSyncExternalStore } from "react";
import { themeAtom } from "@humansignal/ui";
import { JotaiStore } from "../../utils/jotai-store";
import type { ThemePreference } from "../types";

const STORAGE_KEY = "preferred-color-scheme";
const COOKIE_KEY = "mzs_theme";

type StoredValue = "Auto" | "Light" | "Dark";

const toStored = (preference: ThemePreference): StoredValue =>
  preference === "system" ? "Auto" : preference === "dark" ? "Dark" : "Light";

const fromStored = (value: string | null | undefined): ThemePreference => {
  if (value === "Auto") return "system";
  if (value === "Dark") return "dark";
  return "light";
};

const readCookie = (name: string): string | null => {
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
};

const writeCookie = (name: string, value: string) => {
  // 同源首屏快照：服务端模板也会读这个 cookie，写入必须同步且兼容旧浏览器。
  // biome-ignore lint/suspicious/noDocumentCookie: 快照 cookie 需要同步写入，Cookie Store API 不可用时无法降级
  document.cookie = `${name}=${encodeURIComponent(value)}; path=/; max-age=31536000; SameSite=Lax`;
};

const systemPrefersDark = () => !!window.matchMedia?.("(prefers-color-scheme: dark)").matches;

export const resolveTheme = (preference: ThemePreference): "light" | "dark" =>
  preference === "system" ? (systemPrefersDark() ? "dark" : "light") : preference;

/** 首屏快照：cookie > localStorage（与 ThemeToggle 共享）> 浅色。 */
export const readThemeSnapshot = (): ThemePreference => {
  try {
    const fromCookie = readCookie(COOKIE_KEY);
    if (fromCookie === "light" || fromCookie === "dark" || fromCookie === "system") return fromCookie;
    return fromStored(window.localStorage.getItem(STORAGE_KEY));
  } catch {
    return "light";
  }
};

let preference: ThemePreference = typeof document === "undefined" ? "light" : readThemeSnapshot();
const listeners = new Set<() => void>();

const apply = () => {
  const resolved = resolveTheme(preference);
  document.documentElement.setAttribute("data-color-scheme", resolved);
  JotaiStore.set(themeAtom, resolved === "dark" ? "Dark" : "Light");
  for (const listener of listeners) listener();
};

export const getThemePreference = () => preference;

export const subscribeTheme = (listener: () => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

/** 切换主题并写入本地快照；是否同步到账户由调用方决定（PATCH /me/preferences）。 */
export const setThemePreference = (next: ThemePreference) => {
  preference = next;
  try {
    window.localStorage.setItem(STORAGE_KEY, toStored(next));
    writeCookie(COOKIE_KEY, next);
  } catch {
    /* ignore */
  }
  apply();
};

/** 在 React 渲染前调用：立即应用快照，并跟随系统变化。 */
export const bootstrapTheme = () => {
  apply();
  window.matchMedia?.("(prefers-color-scheme: dark)").addEventListener?.("change", () => {
    if (preference === "system") apply();
  });
  window.addEventListener("storage", (event) => {
    if (event.key !== STORAGE_KEY) return;
    preference = fromStored(event.newValue);
    apply();
  });
};

export const useTheme = () => {
  const current = useSyncExternalStore(subscribeTheme, getThemePreference, getThemePreference);
  const set = useCallback((next: ThemePreference) => setThemePreference(next), []);

  return { preference: current, resolved: resolveTheme(current), setPreference: set };
};
