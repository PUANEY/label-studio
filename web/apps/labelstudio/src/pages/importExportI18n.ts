import { hasString, registerStrings, useI18n } from "@humansignal/core/lib/i18n";

registerStrings({
  "native_import.title": { "zh-CN": "导入数据", "en-US": "Import Data" },
  "native_import.cancel": { "zh-CN": "取消", "en-US": "Cancel" },
  "native_import.cancel_label": { "zh-CN": "取消导入", "en-US": "Cancel import" },
  "native_import.submit": { "zh-CN": "导入", "en-US": "Import" },
  "native_import.submit_label": { "zh-CN": "完成导入", "en-US": "Finish import" },
  "native_import.dataset_url": { "zh-CN": "数据集 URL", "en-US": "Dataset URL" },
  "native_import.add_url": { "zh-CN": "添加 URL", "en-US": "Add URL" },
  "native_import.or": { "zh-CN": "或", "en-US": "or" },
  "native_import.upload": { "zh-CN": "上传文件", "en-US": "Upload Files" },
  "native_import.upload_label": { "zh-CN": "上传文件", "en-US": "Upload file" },
  "native_import.upload_more": { "zh-CN": "上传更多文件", "en-US": "Upload More Files" },
  "native_import.csv": { "zh-CN": "将 CSV/TSV 作为", "en-US": "Treat CSV/TSV as" },
  "native_import.tasks": { "zh-CN": "任务列表", "en-US": "List of tasks" },
  "native_import.time_series": { "zh-CN": "时间序列或完整文本文件", "en-US": "Time Series or Whole Text File" },
  "native_import.uploaded": { "zh-CN": "已上传 {count} 个文件", "en-US": "{count} files uploaded" },
  "native_import.drag": { "zh-CN": "将文件拖放到此处", "en-US": "Drag & drop files here" },
  "native_import.browse": { "zh-CN": "或点击浏览", "en-US": "or click to browse" },
  "native_import.images": { "zh-CN": "图片", "en-US": "Images" },
  "native_import.audio": { "zh-CN": "音频", "en-US": "Audio" },
  "native_import.video": { "zh-CN": "视频", "en-US": "Video" },
  "native_import.video_tip": {
    "zh-CN": "支持的视频格式取决于浏览器。点击了解详情。",
    "en-US": "Video format support depends on your browser. Click to learn more.",
  },
  "native_import.video_link": {
    "zh-CN": "了解支持的视频格式（在新标签页中打开）",
    "en-US": "Learn more about video format support (opens in a new tab)",
  },
  "native_import.html": { "zh-CN": "HTML / 超文本", "en-US": "HTML / HyperText" },
  "native_import.text": { "zh-CN": "文本", "en-US": "Text" },
  "native_import.structured": { "zh-CN": "结构化数据", "en-US": "Structured data" },
  "native_import.important": { "zh-CN": "注意事项：", "en-US": "Important:" },
  "native_import.recommend": { "zh-CN": "建议使用", "en-US": "We recommend " },
  "native_import.cloud": { "zh-CN": "云存储", "en-US": "Cloud Storage" },
  "native_import.cloud_link": {
    "zh-CN": "云存储文档（在新标签页中打开）",
    "en-US": "Cloud Storage documentation (opens in a new tab)",
  },
  "native_import.upload_limits_intro": { "zh-CN": "，以避免直接上传的", "en-US": " over direct uploads due to " },
  "native_import.upload_limits": { "zh-CN": "上传限制", "en-US": "upload limitations" },
  "native_import.upload_limits_link": {
    "zh-CN": "上传限制文档（在新标签页中打开）",
    "en-US": "Upload limitations documentation (opens in a new tab)",
  },
  "native_import.for_pdf": { "zh-CN": "对于 PDF，请使用", "en-US": "For PDFs, use " },
  "native_import.multi_image": { "zh-CN": "多图标注", "en-US": "multi-image labeling" },
  "native_import.multi_image_link": {
    "zh-CN": "多图标注文档（在新标签页中打开）",
    "en-US": "Multi-image labeling documentation (opens in a new tab)",
  },
  "native_import.cloud_required": {
    "zh-CN": "。JSONL 或 Parquet 文件需要使用云存储（仅限企业版）。",
    "en-US": ". JSONL or Parquet (Enterprise only) files require cloud storage.",
  },
  "native_import.preannotated_tip": { "zh-CN": "参阅文档了解如何", "en-US": "Check the documentation to " },
  "native_import.preannotated": { "zh-CN": "导入预标注数据", "en-US": "import preannotated data" },
  "native_import.period": { "zh-CN": "。", "en-US": "." },
  "native_import.files": { "zh-CN": "文件", "en-US": "Files" },
  "native_import.sample": { "zh-CN": "示例", "en-US": "Sample" },
  "native_import.too_big": { "zh-CN": "导入的文件过大", "en-US": "Imported file is too big" },
  "native_import.unsupported": {
    "zh-CN": "不支持文件“{name}”的类型。",
    "en-US": 'The filetype of file "{name}" is not supported.',
  },
  "native_export.title": { "zh-CN": "导出数据", "en-US": "Export data" },
  "native_export.submit": { "zh-CN": "导出", "en-US": "Export" },
  "native_export.no_tasks": {
    "zh-CN": "项目没有任务，请先导入数据。",
    "en-US": "No tasks in this project. Import data first.",
  },
  "native_export.no_results": {
    "zh-CN": "项目没有已提交的标注，暂无结果可导出。",
    "en-US": "No submitted annotations to export.",
  },
  "native_export.help": {
    "zh-CN": "导出大型项目时遇到超时或其他问题？",
    "en-US": "Having a timeout or trouble exporting large projects?",
  },
  "native_export.choose": {
    "zh-CN": "请选择一种数据集导出格式：",
    "en-US": "You can export dataset in one of the following formats:",
  },
  "native_export.request_intro": {
    "zh-CN": "如需其他格式，请在",
    "en-US": "To request another format, open an issue in the ",
  },
  "native_export.converter": { "zh-CN": "上游转换器仓库", "en-US": "upstream converter repository" },
  "native_export.request_end": { "zh-CN": "中提交议题。", "en-US": "." },
  "native_export.preparing": {
    "zh-CN": "正在准备导出文件，可能需要较长时间。",
    "en-US": "Files are being prepared. It might take long time.",
  },
  "native_export.large_project": {
    "zh-CN": "检测到大型项目（{count} 个任务）",
    "en-US": "Large project detected ({count} tasks)",
  },
  "native_export.large_tip": {
    "zh-CN": "大型导出可能超时。请使用",
    "en-US": "Large exports can time out. Use the ",
  },
  "native_export.cli_sdk": { "zh-CN": "CLI/SDK 导出方式", "en-US": "CLI/SDK export options" },
  "native_export.period": { "zh-CN": "。", "en-US": "." },
  "native_export.timed_out": { "zh-CN": "导出超时", "en-US": "Export timed out" },
  "native_export.sync_tip": {
    "zh-CN": "网页端会同步处理导出请求。大型数据集的导出时间可能超过反向代理的超时限制。",
    "en-US": "The UI processes exports synchronously. Large datasets can exceed reverse-proxy timeouts.",
  },
  "native_export.recommended": { "zh-CN": "推荐方式：", "en-US": "Recommended options:" },
  "native_export.console_intro": { "zh-CN": "使用", "en-US": "Export using the " },
  "native_export.console": { "zh-CN": "控制台命令", "en-US": "console command" },
  "native_export.console_end": { "zh-CN": "导出：", "en-US": ":" },
  "native_export.sdk_intro": { "zh-CN": "可以", "en-US": "Use " },
  "native_export.sdk": { "zh-CN": "通过 SDK 导出快照", "en-US": "export snapshots via the SDK" },
  "native_export.sdk_end": {
    "zh-CN": "，创建并下载快照，无需等待单个网页请求完成。",
    "en-US": " to create and download a snapshot without relying on a single UI request.",
  },
  "native_export.details": { "zh-CN": "更多详情请参阅：", "en-US": "More details in the documentation: " },
  "native_export.timeout_docs": { "zh-CN": "社区版导出超时", "en-US": "Export timeout in Community Edition" },
  "native_export.format.JSON.description": {
    "zh-CN": "原始 JSON 条目列表，包含数据和标注。这是迈智数通用格式。",
    "en-US": "List of items in raw JSON format, including data and annotations. This is the common export format.",
  },
});

// Match the converter's stable format names. Keep upstream display metadata for English and unknown formats.
const formatTitles = new Map([
  ["COCO_WITH_IMAGES", "COCO（含图片）"],
  ["YOLO_WITH_IMAGES", "YOLO（含图片）"],
  ["YOLO_OBB_WITH_IMAGES", "YOLOv8 OBB（含图片）"],
  ["BRUSH_TO_NUMPY", "画笔标注转 NumPy"],
  ["BRUSH_TO_PNG", "画笔标注转 PNG"],
  ["BRUSH_TO_COCO", "画笔标注转 COCO"],
  ["ASR_MANIFEST", "ASR 清单"],
]);

const formatDescriptions = new Map([
  ["JSON_MIN", "仅导出原始 JSON 中的标注数据，使用 from_name 和 to_name 字段。"],
  ["CSV", "以逗号分隔值保存结果，列名由 from_name 和 to_name 字段的值指定。"],
  ["TSV", "以制表符分隔值保存结果，列名由 from_name 和 to_name 字段的值指定。"],
  ["CONLL2003", "CoNLL-2003 命名实体识别挑战使用的常见格式。"],
  ["COCO", "COCO 数据集使用的机器学习格式，适用于目标检测和基于多边形或矩形的图像分割。"],
  ["COCO_WITH_IMAGES", "导出 COCO 格式，并下载关联图片。"],
  ["VOC", "用于目标检测和多边形图像分割的常见 XML 格式。"],
  ["YOLO", "为每张图片生成一个 TXT 文件，记录目标类别、坐标、高度和宽度。"],
  ["YOLO_WITH_IMAGES", "导出 YOLO 格式，并下载关联图片。"],
  ["YOLO_OBB", "为每张图片生成一个 TXT 文件。旋转边界框由四个角点表示，坐标归一化到 0 至 1。"],
  ["YOLO_OBB_WITH_IMAGES", "导出 YOLOv8 OBB 格式，并下载关联图片。"],
  ["BRUSH_TO_NUMPY", "将画笔标注导出为 NumPy 二维数组，每条标注单独输出一张图像。"],
  ["BRUSH_TO_PNG", "将画笔标注导出为 PNG，每条标注单独输出一张图像。"],
  ["BRUSH_TO_COCO", "将用于分割的画笔标注导出为 COCO 格式，并将 RLE 编码的掩码转换为多边形。"],
  ["ASR_MANIFEST", "将音频转录标注导出为 NVIDIA NeMo 模型使用的 JSON 清单，用于自动语音识别。"],
  ["DOCLANG", "将 DocLang 界面的标注打包为 DocLang OPC 归档（document.xml 和页面图像），用于训练 Docling 模型。"],
]);

const formatTags = new Map([
  ["sequence labeling", "序列标注"],
  ["text tagging", "文本标注"],
  ["named entity recognition", "命名实体识别"],
  ["image segmentation", "图像分割"],
  ["object detection", "目标检测"],
  ["keypoints", "关键点"],
  ["speech recognition", "语音识别"],
  ["brush annotations", "画笔标注"],
  ["document", "文档"],
  ["enterprise", "企业版"],
  ["beta", "测试版"],
  ["new", "新增"],
]);

export const useImportExportI18n = () => {
  const { t, isZh, locale } = useI18n();
  return {
    t,
    locale,
    formatTitle: (name: string, title: string) => (isZh ? (formatTitles.get(name) ?? title) : title),
    formatDescription: (name: string, description?: string) => {
      const key = `native_export.format.${name}.description`;
      if (hasString(key)) return t(key);
      return isZh && description ? (formatDescriptions.get(name) ?? description) : description;
    },
    formatTag: (tag: string) => (isZh ? (formatTags.get(tag.toLowerCase()) ?? tag) : tag),
  };
};
