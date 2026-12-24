/**
 * /api/mzs/v1 的最小 HTTP 客户端。
 *
 * - 同源 Session + CSRF；错误统一解析为 MzsApiError（{error:{code,message,fields?,request_id}}）。
 * - 创建/重试/危险操作带 Idempotency-Key，配置编辑带 If-Match。
 * - 不复用 app 的 ApiProvider：定开域的错误 envelope 与旧 API 不同，也不该触发全局错误弹窗。
 */

import type { MzsErrorBody, MzsErrorCode } from "../types";

export const MZS_API_BASE = "/api/mzs/v1";
export const MZS_ACCESS_DENIED_EVENT = "mzs:access-denied";

export class MzsApiError extends Error {
  readonly status: number;
  readonly code: MzsErrorCode;
  readonly fields?: Record<string, string[]>;
  readonly requestId?: string;

  constructor(params: {
    status: number;
    code: MzsErrorCode;
    message: string;
    fields?: Record<string, string[]>;
    requestId?: string;
  }) {
    super(params.message);
    this.name = "MzsApiError";
    this.status = params.status;
    this.code = params.code;
    this.fields = params.fields;
    this.requestId = params.requestId;
  }

  get isUnauthenticated() {
    return this.status === 401;
  }

  get isForbidden() {
    return this.status === 403;
  }

  get isNotFound() {
    return this.status === 404;
  }

  /** 后端尚未提供定开接口（501/网络不可达），与「资源不存在」区分开。 */
  get isUnavailable() {
    return this.status === 501 || this.status === 0;
  }
}

export type QueryParams = Record<string, string | number | boolean | null | undefined | (string | number)[]>;

export interface MzsRequestOptions {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  params?: QueryParams;
  body?: unknown;
  idempotencyKey?: string;
  /** 资源版本；按契约以带引号的形式放进 If-Match。 */
  ifMatch?: number | string;
  signal?: AbortSignal;
}

export interface MzsResponse<T> {
  status: number;
  data: T;
  /** 资源版本（ETag 或响应体 version），用于后续 If-Match。 */
  version: string | null;
}

const readCookie = (name: string): string | null => {
  const match = document.cookie.match(new RegExp(`(?:^|; )${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
};

export const buildUrl = (path: string, params?: QueryParams): string => {
  const base = `${window.APP_SETTINGS?.hostname ?? ""}${MZS_API_BASE}${path}`;
  if (!params) return base;

  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    // 数组参数按重复键展开（契约里 state 可多值）。
    if (Array.isArray(value)) {
      for (const item of value) {
        if (item === undefined || item === null || item === "") continue;
        search.append(key, String(item));
      }
      continue;
    }
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `${base}?${query}` : base;
};

const parseError = async (response: Response): Promise<MzsApiError> => {
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }

  const envelope = (body as MzsErrorBody | null)?.error;
  if (envelope && typeof envelope === "object") {
    return new MzsApiError({
      status: response.status,
      code: envelope.code ?? "INTERNAL_ERROR",
      message: envelope.message ?? response.statusText,
      fields: envelope.fields,
      requestId: envelope.request_id,
    });
  }

  return new MzsApiError({
    status: response.status,
    code:
      response.status === 401
        ? "UNAUTHENTICATED"
        : response.status === 403
          ? "FORBIDDEN"
          : response.status === 404
            ? "NOT_FOUND"
            : "INTERNAL_ERROR",
    message: response.statusText || `HTTP ${response.status}`,
  });
};

/** 真实后端调用。mock 模式下不会走到这里。 */
export const mzsFetch = async <T>(path: string, options: MzsRequestOptions = {}): Promise<MzsResponse<T>> => {
  const { method = "GET", params, body, idempotencyKey, ifMatch, signal } = options;
  const headers: Record<string, string> = { Accept: "application/json" };

  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;
  // 契约要求 If-Match 为带引号的资源版本：^"[0-9]+"$。
  if (ifMatch !== undefined) headers["If-Match"] = `"${String(ifMatch).replace(/"/g, "")}"`;
  if (method !== "GET") {
    const csrf = readCookie("csrftoken") ?? readCookie("csrf_token");
    if (csrf) headers["X-CSRFToken"] = csrf;
  }

  let response: Response;
  try {
    response = await fetch(buildUrl(path, params), {
      method,
      headers,
      credentials: "same-origin",
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if ((error as Error)?.name === "AbortError") throw error;
    throw new MzsApiError({ status: 0, code: "PERSISTENCE_UNAVAILABLE", message: "network unreachable" });
  }

  if (!response.ok) {
    if (response.status === 403 && path.replace(/\/+$/, "") !== "/me/access" && typeof window !== "undefined") {
      window.dispatchEvent(new Event(MZS_ACCESS_DENIED_EVENT));
    }
    throw await parseError(response);
  }

  const version = response.headers.get("ETag");
  if (response.status === 204) return { status: 204, data: null as T, version };

  const data = (await response.json()) as T;
  return { status: response.status, data, version };
};

/**
 * 交付产物下载：每次请求重新鉴权，同源流式返回（包或清单）。
 * 与 mzsFetch 分开：响应体是二进制，不能按 JSON 解析。
 */
export const mzsFetchBlob = async (
  path: string,
  options: { signal?: AbortSignal } = {},
): Promise<{ blob: Blob; filename: string | null }> => {
  const route = path.startsWith(`${MZS_API_BASE}/`) ? path.slice(MZS_API_BASE.length) : path;
  let response: Response;
  try {
    response = await fetch(buildUrl(route), {
      method: "GET",
      headers: { Accept: "*/*" },
      credentials: "same-origin",
      signal: options.signal,
    });
  } catch (error) {
    if ((error as Error)?.name === "AbortError") throw error;
    throw new MzsApiError({ status: 0, code: "PERSISTENCE_UNAVAILABLE", message: "network unreachable" });
  }

  if (!response.ok) throw await parseError(response);

  const disposition = response.headers.get("Content-Disposition") ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition);
  const filename = match ? decodeURIComponent(match[1]) : null;

  return { blob: await response.blob(), filename };
};
