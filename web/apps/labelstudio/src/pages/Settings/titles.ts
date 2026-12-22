import { registerStrings, t } from "@humansignal/core/lib/i18n";

const titles = {
  General: "常规",
  "Labeling Interface": "标注界面",
  "Labeling Interface Settings": "标注界面设置",
  Annotation: "标注",
  Model: "模型",
  Predictions: "预测",
  "Cloud Storage": "云存储",
  Webhooks: "Webhook",
  "Danger Zone": "危险操作",
};

const key = (title: keyof typeof titles) => `legacySettings.${title}`;
registerStrings(
  Object.fromEntries(Object.entries(titles).map(([en, zh]) => [`legacySettings.${en}`, { "en-US": en, "zh-CN": zh }])),
);

export const settingsTitle = (title: keyof typeof titles) => t(key(title));
