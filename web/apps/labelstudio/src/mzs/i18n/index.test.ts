import { formatBytes, getLocale, setLocale, t, translateErrorCode } from "./index";

/** 共享进程里跑多个测试文件：每个用例结束后恢复初始 locale，避免污染原生英文断言。 */
const initialLocale = getLocale();
import { enUS, zhCN } from "./dictionary";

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
    expect(translateErrorCode("SOMETHING_NEW", "raw message")).toBe("raw message");
  });

  it("formats bytes without inventing a value for unknown storage", () => {
    expect(formatBytes(25_375_543)).toBe("24.2 MB");
    expect(formatBytes(0)).toBe("0 B");
  });
});
