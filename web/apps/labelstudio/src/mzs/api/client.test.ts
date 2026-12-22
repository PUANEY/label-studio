import { mzsFetchBlob } from "./client";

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
