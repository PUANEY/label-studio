/**
 * 标注配置的基础结构校验（前端与 mock 共用）。
 *
 * 只拦截明显不完整的配置：最终以服务端校验为准，mock 也按同一规则拒绝，
 * 避免「mock 通过、真实后端拒绝」的差异（评审 P1-5）。
 */

export type LabelConfigError = "empty" | "missing-view" | "missing-control";

/** 从标注配置里粗略解析标签名，仅用于预览。 */
export const parseLabels = (config: string): string[] => {
  const labels = new Set<string>();
  const pattern = /<(Label|Choice)\b[^>]*\bvalue="([^"]+)"/g;
  let match = pattern.exec(config);
  while (match) {
    labels.add(match[2]);
    match = pattern.exec(config);
  }
  return [...labels];
};

export const validateLabelConfig = (config: string): LabelConfigError | null => {
  const trimmed = config.trim();
  if (!trimmed) return "empty";
  if (!trimmed.includes("<View") || !trimmed.includes("</View>")) return "missing-view";
  if (parseLabels(trimmed).length === 0 && !/<TextArea|<Text\b|<Choices\b/.test(trimmed)) return "missing-control";
  return null;
};
