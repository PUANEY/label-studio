/**
 * DM 文案表守卫：批量改写曾把 13 个条目的中英文值清空，这里做结构校验。
 */

import { readFileSync } from "node:fs";
import { dmStrings } from "./strings";

const SOURCE = readFileSync(new URL("./strings.ts", import.meta.url), "utf8");

describe("dm strings", () => {
  it("has a non-empty zh-CN and en-US for every entry", () => {
    const broken = Object.entries(dmStrings)
      .filter(([, entry]) => !entry?.["zh-CN"] || !entry?.["en-US"])
      .map(([key]) => key);

    expect(broken).toEqual([]);
  });

  it("declares every key only once in the source", () => {
    const keys = [...SOURCE.matchAll(/^\s*"([^"]+)":\s*\{/gm)].map((match) => match[1]);
    const duplicates = keys.filter((key, index) => keys.indexOf(key) !== index);

    expect(duplicates).toEqual([]);
  });

  it("registers into the shared locale runtime", async () => {
    await import("./index");
    const { t } = await import("@humansignal/core/lib/i18n");

    expect(t("dm.toolbar.actions")).not.toBe("dm.toolbar.actions");
    expect(t("dm.filters.op_contains")).not.toBe("dm.filters.op_contains");
    expect(t("dm.row_actions.label")).not.toBe("dm.row_actions.label");
  });
});
