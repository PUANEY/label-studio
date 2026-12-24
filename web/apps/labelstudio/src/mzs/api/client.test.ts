import { MZS_ACCESS_DENIED_EVENT, mzsFetch, mzsFetchBlob } from "./client";

describe("mzs delivery download", () => {
  it("requests the server-provided path with one API prefix", async () => {
    const previousFetch = globalThis.fetch;
    const path = "/api/mzs/v1/deliveries/test/files/package";
    const fetch = mock(async () => new Response("package bytes"));
    globalThis.fetch = fetch as unknown as typeof globalThis.fetch;
    try {
      const result = await mzsFetchBlob(path);
      expect(fetch).toHaveBeenCalledWith(`${window.APP_SETTINGS?.hostname ?? ""}${path}`, {
        method: "GET",
        headers: { Accept: "*/*" },
        credentials: "same-origin",
        signal: undefined,
      });
      expect(await result.blob.text()).toBe("package bytes");
    } finally {
      globalThis.fetch = previousFetch;
    }
  });
});

describe("mzs 403 access refresh signal", () => {
  it("signals a permission refresh for business endpoints but not for /me/access", async () => {
    const previousFetch = globalThis.fetch;
    let received = 0;
    const listener = () => {
      received += 1;
    };
    window.addEventListener(MZS_ACCESS_DENIED_EVENT, listener);
    globalThis.fetch = mock(
      async () => new Response('{"error":{"code":"PERMISSION_DENIED","message":"no"}}', { status: 403 }),
    );
    try {
      await expect(mzsFetch("/projects")).rejects.toMatchObject({ status: 403 });
      await expect(mzsFetch("/me/access")).rejects.toMatchObject({ status: 403 });
      expect(received).toBe(1);
    } finally {
      window.removeEventListener(MZS_ACCESS_DENIED_EVENT, listener);
      globalThis.fetch = previousFetch;
    }
  });
});
