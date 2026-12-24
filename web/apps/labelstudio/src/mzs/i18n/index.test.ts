import { enUS, zhCN } from "./dictionary";
import { formatBytes, getLocale, setLocale, t, translateErrorCode } from "./index";

/** 共享进程里跑多个测试文件：每个用例结束后恢复初始 locale，避免污染原生英文断言。 */
const initialLocale = getLocale();

describe("mzs i18n", () => {
  afterEach(() => {
    setLocale(initialLocale);
  });

  it("keeps both dictionaries complete", () => {
    expect(Object.keys(enUS).sort()).toEqual(Object.keys(zhCN).sort());
  });

  it("interpolates variables and follows the active locale", () => {
    setLocale("zh-CN");
    expect(t("common.total", { n: 3 })).toBe("共 3 项");

    setLocale("en-US");
    expect(getLocale()).toBe("en-US");
    expect(t("common.total", { n: 3 })).toBe("3 items");
    expect(document.documentElement.getAttribute("lang")).toBe("en-US");
  });

  it("localizes stable error codes and falls back for unknown ones", () => {
    setLocale("zh-CN");
    expect(translateErrorCode("LAST_ADMIN_REQUIRED", "raw")).toBe("必须保留至少一个有效组织管理员");
    expect(translateErrorCode("ROLE_HAS_MEMBERS", "raw")).toBe("该角色仍有关联用户，请先移除或转派后再删除");
    setLocale("en-US");
    expect(translateErrorCode("ROLE_HAS_MEMBERS", "raw")).toBe(
      "This role still has assigned members; remove or reassign them first",
    );
    setLocale("zh-CN");
    expect(translateErrorCode("SOMETHING_NEW", "raw message")).toBe("raw message");
  });

  it.each(["zh-CN", "en-US"] as const)("localizes the job API vocabulary in %s", (locale) => {
    setLocale(locale);
    const kinds = ["all", "prelabel", "delivery", "maintenance"] as const;
    const states = [
      "queued",
      "running",
      "pausing",
      "paused",
      "canceling",
      "canceled",
      "succeeded",
      "partial_failed",
      "failed",
    ] as const;
    const phases = ["inference", "offline_generate", "snapshot", "convert", "package", "publish", "purge"] as const;
    const keys = [
      ...kinds.map((kind) => `jobs.kind.${kind}` as const),
      ...states.map((state) => `jobs.state.${state}` as const),
      ...phases.map((phase) => `jobs.phase.${phase}` as const),
    ];
    for (const key of keys) {
      expect(t(key)).toBeTruthy();
      expect(t(key)).not.toBe(`mzs.${key}`);
    }
    const errorCodes = [
      "ACCESS_REVOKED",
      "CONVERSION_FAILED",
      "ENDPOINT_NOT_ALLOWED",
      "HANDLER_UNAVAILABLE",
      "INCOMPATIBLE_CONFIG",
      "INCOMPLETE_JOB",
      "INPUT_REVISION_CHANGED",
      "INVALID_MODEL_OUTPUT",
      "INVALID_PRELABEL_SNAPSHOT",
      "INVALID_PURGE_SNAPSHOT",
      "JOB_EXECUTION_FAILED",
      "MAINTENANCE_LATCH_LOST",
      "MAINTENANCE_LOCKED",
      "MODEL_REVISION_CHANGED",
      "MODEL_UNAVAILABLE",
      "PAYLOAD_TOO_LARGE",
      "POLICY_VERSION_CHANGED",
      "PRELABEL_DISABLED",
      "PRELABEL_UNAVAILABLE",
      "PURGE_DISABLED",
      "SNAPSHOT_EXPIRED",
      "SOURCE_CHANGED",
      "UNSUPPORTED_ADAPTER",
      "UPSTREAM_REJECTED",
      "UPSTREAM_TEMPORARY",
    ];
    for (const code of errorCodes) {
      const label = translateErrorCode(code, "");
      expect(label).toBeTruthy();
      expect(label).not.toBe(`error.${code}`);
    }
  });

  it("formats bytes without inventing a value for unknown storage", () => {
    expect(formatBytes(25_375_543)).toBe("24.2 MB");
    expect(formatBytes(0)).toBe("0 B");
  });
});
