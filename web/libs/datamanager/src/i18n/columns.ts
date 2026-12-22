import { registerStrings } from "@humansignal/core/lib/i18n";
import { t } from "./index";

// Only top-level built-in task metadata is translated. Task data and custom columns
// can use the same titles, but have different IDs and must keep their original text.
const columns = {
  id: ["ID", "ID", "Task ID", "任务 ID"],
  inner_id: [
    "Inner ID",
    "内部 ID",
    "Internal task ID starting from 1 for the current project",
    "当前项目中从 1 开始的内部任务 ID",
  ],
  completed_at: [
    "Completed",
    "完成时间",
    "Latest annotation time, set once the task has all required annotations",
    "任务达到所需标注数量后的最近标注时间",
  ],
  total_annotations: ["Annotations", "标注", "Total annotations per task", "每个任务的标注总数"],
  cancelled_annotations: ["Cancelled", "已跳过", "Total cancelled (skipped) annotations", "跳过的标注总数"],
  total_predictions: ["Predictions", "预测", "Total predictions per task", "每个任务的预测总数"],
  annotators: ["Annotated by", "标注者", "All users who completed the task", "完成该任务的所有用户"],
  annotations_results: [
    "Annotation results",
    "标注结果",
    "Annotation results stacked over all annotations",
    "汇总所有标注结果",
  ],
  annotations_ids: ["Annotation IDs", "标注 ID", "Annotation IDs stacked over all annotations", "汇总所有标注 ID"],
  predictions_score: [
    "Prediction score",
    "预测分数",
    "Average prediction score over all task predictions",
    "该任务所有预测的平均分数",
  ],
  predictions_model_versions: [
    "Prediction model versions",
    "预测模型版本",
    "Model versions aggregated over all predictions",
    "汇总所有预测使用的模型版本",
  ],
  predictions_results: [
    "Prediction results",
    "预测结果",
    "Prediction results stacked over all predictions",
    "汇总所有预测结果",
  ],
  file_upload: ["Upload filename", "上传文件名", "Filename of uploaded file", "上传文件的名称"],
  storage_filename: ["Storage filename", "存储文件名", "Filename from import storage", "导入存储中的文件名"],
  created_at: ["Created at", "创建时间", "Task creation time", "任务创建时间"],
  updated_at: ["Updated at", "更新时间", "Task update time", "任务更新时间"],
  updated_by: ["Updated by", "更新者", "User who did the last task update", "最后更新任务的用户"],
  avg_lead_time: ["Lead Time", "标注耗时", "Average lead time over all annotations", "所有标注的平均耗时"],
  draft_exists: ["Drafts", "草稿", "True if at least one draft exists for the task", "该任务是否至少有一份草稿"],
} as const;

const strings = new Map(
  Object.entries(columns).map(([id, [enTitle, zhTitle, enHelp, zhHelp]]) => [
    `tasks:${id}`,
    { title: { "en-US": enTitle, "zh-CN": zhTitle }, help: { "en-US": enHelp, "zh-CN": zhHelp } },
  ]),
);

registerStrings(
  Object.fromEntries(
    Array.from(strings).flatMap(([id, entry]) => [
      [`dm.columns.${id}.title`, entry.title],
      [`dm.columns.${id}.help`, entry.help],
    ]),
  ),
);

type Column = { id?: string; title?: string | null; help?: string | null };

function columnText(column: Column | null | undefined, field: "title" | "help") {
  const id = column?.id;
  const raw = column?.[field];
  return id && raw && raw === strings.get(id)?.[field]["en-US"] ? t(`dm.columns.${id}.${field}`) : raw;
}

export const columnTitle = (column: Column | null | undefined) => columnText(column, "title");
export const columnHelp = (column: Column | null | undefined) => columnText(column, "help");
