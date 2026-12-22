import type { useSettingsCopy } from "../../settingsCopy";

export type StorageCopy = ReturnType<typeof useSettingsCopy>;

export const presignCopy = (copy: StorageCopy) => ({
  label: copy(
    "Use pre-signed URLs (On) / Proxy through the platform (Off)",
    "使用预签名 URL（开启）/ 通过平台代理（关闭）",
  ),
  description: copy(
    "When pre-signed URLs are enabled, all data bypasses the platform and user browsers directly read data from storage",
    "启用预签名 URL 后，浏览器会直接从存储读取数据，无需经过平台。",
  ),
});

export const presignTtlLabel = (copy: StorageCopy) =>
  copy("Expire pre-signed URLs (minutes)", "预签名 URL 有效期（分钟）");
