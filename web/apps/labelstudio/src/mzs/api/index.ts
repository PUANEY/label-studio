/**
 * 定开域请求入口：真实后端与浏览器内 mock 的统一分发。
 *
 * 模式：
 * - `real`  只打 /api/mzs/v1（生产默认）；
 * - `mock`  只走浏览器内 mock（后端未接通时用于打通可见路径）；
 * - `auto`  仅开发构建可用：探测一次 `GET /me/access`，只有后端明确「不存在」（404/501）才整会话回落 mock。
 *
 * 安全约束（审计 P0-2）：
 * - 生产构建固定 `real`，`auto` 不可用；
 * - 网络错误、5xx、401/403 一律不回落，直接把错误交给页面；
 * - 回落只发生在探测阶段，单条资源的 404/403/409 不会被当成「后端不存在」。
 *
 * 覆盖优先级：URL `?mzs_api=` > localStorage `mzs.api.mode` > window.APP_SETTINGS.mzs_api > 构建默认值。
 */

import { MzsApiError, mzsFetch, mzsFetchBlob, type MzsRequestOptions, type MzsResponse } from "./client";
import { mockServer, type MockScenario } from "./mock/store";

export type MzsApiMode = "auto" | "mock" | "real";
export type ResolvedMode = "mock" | "real";

const MODE_STORAGE_KEY = "mzs.api.mode";
const FALLBACK_KEY = "mzs.api.fallback";

/** 只有开发构建允许 auto 回落；生产固定 real。 */
const IS_DEV_BUILD = process.env.NODE_ENV !== "production";

const defaultMode = (): MzsApiMode => (IS_DEV_BUILD ? "auto" : "real");

const readOverride = (): MzsApiMode | null => {
  try {
    const fromQuery = new URLSearchParams(window.location.search).get("mzs_api");
    if (fromQuery === "mock" || fromQuery === "real" || fromQuery === "auto") return fromQuery;
    const stored = window.localStorage.getItem(MODE_STORAGE_KEY);
    if (stored === "mock" || stored === "real" || stored === "auto") return stored;
  } catch {
    /* ignore */
  }
  const fromSettings = (window.APP_SETTINGS as { mzs_api?: string } | undefined)?.mzs_api;
  if (fromSettings === "mock" || fromSettings === "real" || fromSettings === "auto") return fromSettings;
  return null;
};

let resolved: ResolvedMode | null = null;
let resolving: Promise<ResolvedMode> | null = null;
const listeners = new Set<() => void>();

const notify = () => {
  for (const listener of listeners) listener();
};

export const subscribeMode = (listener: () => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

/**
 * 当前生效的来源。显式覆盖（URL / localStorage / APP_SETTINGS）永远优先，
 * 避免同一进程里先跑过 mock 再切到 real 时读到旧的解析结果。
 */
export const getResolvedMode = (): ResolvedMode | null => {
  const override = readOverride();
  if (override === "mock" || override === "real") return override;
  return resolved;
};

const setResolved = (mode: ResolvedMode) => {
  if (resolved === mode) return;
  resolved = mode;
  try {
    window.sessionStorage.setItem(FALLBACK_KEY, mode);
  } catch {
    /* ignore */
  }
  notify();
};

const probe = async (): Promise<ResolvedMode> => {
  try {
    await mzsFetch("/me/access");
    return "real";
  } catch (error) {
    if (error instanceof MzsApiError) {
      // 只有后端明确「没有这条路由」才回落；网络不可达、5xx、401/403 都保持 real。
      if (error.status === 404 || error.status === 501 || error.status === 405) return "mock";
      return "real";
    }
    return "real";
  }
};

export const resolveMode = async (): Promise<ResolvedMode> => {
  const override = readOverride();
  if (override === "mock" || override === "real") {
    setResolved(override);
    return override;
  }
  // 生产构建下 auto 不可用：即使有人写了 ?mzs_api=auto 也按 real 处理。
  const wanted: MzsApiMode = override ?? defaultMode();
  if (wanted !== "auto" || !IS_DEV_BUILD) {
    setResolved("real");
    return "real";
  }
  if (resolved) return resolved;
  if (resolving) return resolving;

  resolving = (async () => {
    try {
      const cached = window.sessionStorage.getItem(FALLBACK_KEY);
      if (cached === "mock" || cached === "real") {
        setResolved(cached);
        return cached;
      }
    } catch {
      /* ignore */
    }
    const mode = await probe();
    setResolved(mode);
    return mode;
  })();

  return resolving;
};

/** 是否处于允许回落的开发构建。 */
export const isDevBuild = () => IS_DEV_BUILD;

export const setMode = (mode: MzsApiMode) => {
  try {
    window.localStorage.setItem(MODE_STORAGE_KEY, mode);
    window.sessionStorage.removeItem(FALLBACK_KEY);
  } catch {
    /* ignore */
  }
  resolved = null;
  resolving = null;
  notify();
};

export const mzsRequest = async <T>(
  method: string,
  path: string,
  options: MzsRequestOptions = {},
): Promise<MzsResponse<T>> => {
  const mode = await resolveMode();
  if (mode === "mock") {
    return mockServer.handle<T>(method, path, options);
  }
  return mzsFetch<T>(path, { ...options, method: method as MzsRequestOptions["method"] });
};

export const setMockScenario = (scenario: MockScenario) => mockServer.setScenario(scenario);
export const getMockScenario = (): MockScenario => mockServer.getScenario();
export const resetMock = () => mockServer.reset();

/**
 * 下载交付产物（包 / 清单）。
 * 真实模式走同源流式接口（每次重新鉴权）；mock 模式返回内存字节。
 */
export const mzsDownload = async (path: string): Promise<{ blob: Blob; filename: string | null }> => {
  const mode = await resolveMode();
  if (mode === "mock") {
    const file = await mockServer.downloadFile(path);
    if (!file) {
      throw new MzsApiError({ status: 404, code: "NOT_FOUND", message: "artifact is not available" });
    }
    const blob = new Blob([file.bytes as unknown as BlobPart], { type: "application/octet-stream" });
    return { blob, filename: file.filename };
  }
  return mzsFetchBlob(path);
};
