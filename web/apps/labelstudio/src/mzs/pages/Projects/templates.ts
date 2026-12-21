/**
 * 新建项目第二步的内置标注模板与标签解析。
 *
 * 真实模式下模板来自原生 `GET /api/templates`；mock 模式下没有原生后端，这里提供一组常用模板，
 * 只用于打通可见路径，不代表完整模板库。
 */

export interface ProjectTemplate {
  id: string;
  title_zh: string;
  title_en: string;
  config: string;
}

export const PROJECT_TEMPLATES: ProjectTemplate[] = [
  {
    id: "image-classification",
    title_zh: "图像分类",
    title_en: "Image classification",
    config: `<View>
  <Image name="image" value="$image"/>
  <Choices name="choice" toName="image" choice="single">
    <Choice value="是"/>
    <Choice value="否"/>
  </Choices>
</View>`,
  },
  {
    id: "object-detection",
    title_zh: "目标检测（2D 框）",
    title_en: "Object detection (2D box)",
    config: `<View>
  <Image name="image" value="$image" zoom="true"/>
  <RectangleLabels name="label" toName="image">
    <Label value="车辆" background="#1d6fe8"/>
    <Label value="行人" background="#22a06b"/>
    <Label value="非机动车" background="#e8a21d"/>
  </RectangleLabels>
</View>`,
  },
  {
    id: "text-classification",
    title_zh: "文本分类",
    title_en: "Text classification",
    config: `<View>
  <Text name="text" value="$text"/>
  <Choices name="category" toName="text" choice="single">
    <Choice value="正面"/>
    <Choice value="中性"/>
    <Choice value="负面"/>
  </Choices>
</View>`,
  },
  {
    id: "named-entity-recognition",
    title_zh: "命名实体识别（NER）",
    title_en: "Named entity recognition",
    config: `<View>
  <Labels name="label" toName="text">
    <Label value="人名" background="#1d6fe8"/>
    <Label value="地名" background="#22a06b"/>
    <Label value="机构" background="#e8a21d"/>
  </Labels>
  <Text name="text" value="$text"/>
</View>`,
  },
  {
    id: "audio-transcription",
    title_zh: "音频转写（ASR）",
    title_en: "Audio transcription",
    config: `<View>
  <Audio name="audio" value="$audio"/>
  <TextArea name="transcription" toName="audio" editable="true" maxSubmissions="1"/>
</View>`,
  },
];

/** 从标注配置里粗略解析标签名，仅用于预览；正式校验在服务端。 */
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

/** 客户端的基础结构检查：只拦截明显不完整的配置，最终以服务端校验为准。 */
export const validateLabelConfig = (config: string): string | null => {
  const trimmed = config.trim();
  if (!trimmed) return "empty";
  if (!trimmed.includes("<View") || !trimmed.includes("</View>")) return "missing-view";
  if (parseLabels(trimmed).length === 0 && !/<TextArea|<Text\b|<Choices\b/.test(trimmed)) return "missing-control";
  return null;
};
