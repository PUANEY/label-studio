/**
 * 审计 P0-2：auto 回落只在开发构建可用，且网络错误不得回落演示数据。
 */

import { MzsApiError } from "./client";

const loadModule = async () => {
  // 每个用例都要新的模块状态。
  return import(`./index?case=${Date.now()}-${Math.random()}`);
};

const jsonResponse = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("mzs api mode", () => {
  afterEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  it("falls back to mock only when the backend route is missing", async () => {
    (globalThis as { fetch: unknown }).fetch = mock(async () =>
      jsonResponse(404, { error: { code: "NOT_FOUND", message: "missing", request_id: "t" } }),
    );
    const { resolveMode } = await loadModule();
    expect(await resolveMode()).toBe("mock");
  });

  it("never falls back on network errors, 5xx or auth failures", async () => {
    for (const failure of [
      async () => {
        throw new TypeError("network down");
      },
      async () => jsonResponse(500, { error: { code: "PERSISTENCE_UNAVAILABLE", message: "x", request_id: "t" } }),
      async () => jsonResponse(401, { error: { code: "AUTHENTICATION_REQUIRED", message: "x", request_id: "t" } }),
      async () => jsonResponse(403, { error: { code: "PERMISSION_DENIED", message: "x", request_id: "t" } }),
    ]) {
      (globalThis as { fetch: unknown }).fetch = mock(failure);
      const { resolveMode } = await loadModule();
      expect(await resolveMode()).toBe("real");
    }
  });

  it("honours an explicit mock override", async () => {
    window.localStorage.setItem("mzs.api.mode", "mock");
    (globalThis as { fetch: unknown }).fetch = mock(async () => jsonResponse(200, {}));
    const { resolveMode } = await loadModule();
    expect(await resolveMode()).toBe("mock");
  });

  it("treats auto as real outside a dev build", async () => {
    const previous = process.env.NODE_ENV;
    // @ts-expect-error 测试里临时改写构建标志
    process.env.NODE_ENV = "production";
    try {
      (globalThis as { fetch: unknown }).fetch = mock(async () =>
        jsonResponse(404, { error: { code: "NOT_FOUND", message: "missing", request_id: "t" } }),
      );
      const { resolveMode, isDevBuild } = await loadModule();
      expect(isDevBuild()).toBe(false);
      expect(await resolveMode()).toBe("real");
    } finally {
      // @ts-expect-error 还原
      process.env.NODE_ENV = previous;
    }
  });

  it("surfaces a not-found error untouched once the mode is real", async () => {
    (globalThis as { fetch: unknown }).fetch = mock(async () =>
      jsonResponse(404, { error: { code: "NOT_FOUND", message: "missing", request_id: "t" } }),
    );
    const { mzsRequest } = await loadModule();
    window.localStorage.setItem("mzs.api.mode", "real");
    await expect(mzsRequest("GET", "/projects/999")).rejects.toBeInstanceOf(MzsApiError);
  });
});
