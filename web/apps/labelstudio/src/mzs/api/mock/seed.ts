/**
 * 定开域 mock fixture。数值与截图 01/10–13 的形态对齐，仅用于打通可见路径，不代表 SLA 或真实数据。
 * 与 docs/maizhishu/contracts/fixtures.yaml 的样本不同：后者是 QA 固定样本，本文件是前端可见路径的演示数据。
 */

import { DEFAULT_MENU_TREE, DEFAULT_ROLE_PERMISSIONS, PERMISSION_CODES } from "../../access/catalog";
import { PROJECT_COLOR_PRESETS } from "../../components/ProjectColor/project-color-presets";
import type {
  AccessInfo,
  Delivery,
  DeliveryFormat,
  Job,
  MenuNode,
  ModelEndpoint,
  Overview,
  ProjectSummary,
  SystemRole,
  SystemUser,
  TrendPoint,
} from "../../types";

/** 固定「今天」，让 14 日趋势与截图一致，不随运行日期漂移。 */
export const MOCK_TODAY = "2026-12-15";
export const MOCK_TIMEZONE = "Asia/Shanghai";
export const MOCK_ORG_ID = 1;
const MOCK_PROJECT_COLORS = PROJECT_COLOR_PRESETS.map((preset) => preset.value);

export const MOCK_PROJECTS: ProjectSummary[] = [
  {
    id: 45,
    title: "新项目 #45",
    description: "",
    color: MOCK_PROJECT_COLORS[0],
    creator: { id: 3, display_name: "王十九", email: "admin@mzs.local" },
    created_at: "2026-12-15T09:12:00+08:00",
    total: 0,
    finished: 0,
    status: "pending",
    version: 1,
  },
  {
    id: 44,
    title: "导入功能自动化测试",
    description: "",
    color: MOCK_PROJECT_COLORS[1],
    creator: { id: 3, display_name: "王十九", email: "admin@mzs.local" },
    created_at: "2026-12-14T16:40:00+08:00",
    total: 16,
    finished: 0,
    status: "pending",
    version: 3,
  },
  {
    id: 43,
    title: "工业设备传感器时序异常检测",
    description: "",
    color: MOCK_PROJECT_COLORS[2],
    creator: { id: 3, display_name: "王十九", email: "admin@mzs.local" },
    created_at: "2026-12-12T11:05:00+08:00",
    total: 7,
    finished: 0,
    status: "in_progress",
    version: 2,
  },
  {
    id: 42,
    title: "中文合同与公告结构化抽取（HTML）",
    description: "",
    color: MOCK_PROJECT_COLORS[3],
    creator: { id: 1, display_name: "王质检", email: "annotator.wang@mzs.local" },
    created_at: "2026-12-10T14:22:00+08:00",
    total: 8,
    finished: 4,
    status: "in_progress",
    version: 5,
  },
  {
    id: 41,
    title: "视频目标追踪与场景标注",
    description: "",
    color: MOCK_PROJECT_COLORS[4],
    creator: { id: 2, display_name: "李标注", email: "annotator.li@mzs.local" },
    created_at: "2026-12-08T10:49:00+08:00",
    total: 5,
    finished: 5,
    status: "completed",
    version: 7,
  },
  {
    id: 40,
    title: "中文语音转写与音频分类（ASR）",
    description: "",
    color: MOCK_PROJECT_COLORS[5],
    creator: { id: 1, display_name: "王质检", email: "annotator.wang@mzs.local" },
    created_at: "2026-12-08T09:30:00+08:00",
    total: 8,
    finished: 4,
    status: "in_progress",
    version: 4,
  },
];

/** 其余 8 个项目不在首页最近列表里，只为让计数与项目列表自洽。 */
const HIDDEN_PROJECTS: (Pick<ProjectSummary, "total" | "finished" | "status"> & {
  id: number;
  title: string;
  description: string;
})[] = [
  {
    id: 39,
    title: "中文大模型回复排序与评估（RLHF）",
    description: "基于人类反馈强化学习的数据标注与评估",
    total: 20,
    finished: 20,
    status: "completed",
  },
  {
    id: 38,
    title: "中文电商评论情感与意图分类",
    description: "全量已标注完成的电商评论数据",
    total: 12,
    finished: 12,
    status: "completed",
  },
  {
    id: 37,
    title: "中文新闻命名实体识别（NER）",
    description: "面向科技、财经与民生新闻的实体标注",
    total: 10,
    finished: 6,
    status: "in_progress",
  },
  {
    id: 36,
    title: "中文票据与街景 OCR 识别",
    description: "结合真实中文街景招牌与票据样本",
    total: 9,
    finished: 3,
    status: "in_progress",
  },
  {
    id: 35,
    title: "医疗影像病灶分割",
    description: "多模态影像的分割标注样例",
    total: 8,
    finished: 8,
    status: "completed",
  },
  {
    id: 34,
    title: "客服对话意图与槽位标注",
    description: "面向多轮对话的意图与槽位",
    total: 6,
    finished: 2,
    status: "in_progress",
  },
  { id: 33, title: "法律法规条款分类", description: "已完成的历史项目", total: 4, finished: 4, status: "completed" },
  {
    id: 32,
    title: "导入功能自动化测试（历史）",
    description: "用于验证导入弹框各种分支",
    total: 11,
    finished: 0,
    status: "pending",
  },
];

/** 项目列表用的全量项目（最近 6 个 + 其余 8 个）。 */
export const MOCK_ALL_PROJECTS: ProjectSummary[] = [
  ...MOCK_PROJECTS,
  ...HIDDEN_PROJECTS.map((project, index) => ({
    id: project.id,
    title: project.title,
    description: project.description,
    color: MOCK_PROJECT_COLORS[index % MOCK_PROJECT_COLORS.length],
    creator: { id: 3, display_name: "王十九", email: "admin@mzs.local" },
    created_at: `2026-11-${String(28 - index).padStart(2, "0")}T09:00:00+08:00`,
    total: project.total,
    finished: project.finished,
    status: project.status,
    version: 1,
  })),
];

/** 项目详情的原生字段（前端 mock 扩展；真实模式来自原生项目接口）。 */
export const MOCK_PROJECT_NATIVE: Record<number, { label_config: string; sampling: string }> = {
  45: {
    label_config:
      '<View>\n  <Image name="image" value="$image"/>\n  <RectangleLabels name="label" toName="image">\n    <Label value="车辆" background="#1d6fe8"/>\n    <Label value="行人" background="#22a06b"/>\n  </RectangleLabels>\n</View>',
    sampling: "Sequential sampling",
  },
};

export const DEFAULT_LABEL_CONFIG =
  '<View>\n  <Image name="image" value="$image"/>\n  <Choices name="choice" toName="image">\n    <Choice value="是"/>\n    <Choice value="否"/>\n  </Choices>\n</View>';

export const defaultPolicy = () => ({
  enabled: false,
  trigger: "manual" as const,
  display_threshold: 0.35,
  auto_accept: false,
  accept_threshold: 0.9,
  version: 1,
});

const TREND_VALUES = [12, 3, 0, 0, 0, 0, 64, 0, 0, 0, 0, 0, 0, 0];

const shiftDate = (isoDate: string, days: number): string => {
  const date = new Date(`${isoDate}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
};

export const buildTrend = (today = MOCK_TODAY): TrendPoint[] =>
  TREND_VALUES.map((task_count, index) => ({ date: shiftDate(today, index - (TREND_VALUES.length - 1)), task_count }));

export const MOCK_OVERVIEW: Overview = (() => {
  const all = MOCK_ALL_PROJECTS;
  const task_count = all.reduce((sum, p) => sum + p.total, 0);
  const finished_task_count = all.reduce((sum, p) => sum + p.finished, 0);

  return {
    project_count: all.length,
    active_project_count: all.filter((p) => p.status === "in_progress").length,
    task_count,
    finished_task_count,
    completion_rate: task_count > 0 ? finished_task_count / task_count : null,
    storage: {
      bytes: 25_375_543,
      file_count: 98,
      as_of: `${MOCK_TODAY}T09:00:00+08:00`,
      coverage: "managed_only",
    },
    recent_projects: MOCK_PROJECTS,
    trend: buildTrend(),
    as_of: `${MOCK_TODAY}T09:00:00+08:00`,
    timezone: MOCK_TIMEZONE,
  };
})();

/** 内置角色 id 与 permissions.yaml 的 key 一一对应。 */
export const MOCK_ROLE_IDS = { admin: 1, manager: 2, annotator: 3 } as const;

export const MOCK_ROLES: SystemRole[] = [
  {
    id: MOCK_ROLE_IDS.admin,
    key: "admin",
    name: "管理员",
    description: "系统内置管理员，拥有全部菜单与操作权限",
    enabled: true,
    permission_codes: [...PERMISSION_CODES],
    member_count: 1,
    system: true,
    created_at: "2026-12-02T14:24:00+08:00",
    version: 1,
  },
  {
    id: MOCK_ROLE_IDS.manager,
    key: "manager",
    name: "任务管理员",
    description: "负责项目创建、任务管理与存储配置",
    enabled: true,
    permission_codes: DEFAULT_ROLE_PERMISSIONS.manager,
    member_count: 0,
    system: true,
    created_at: "2026-12-02T14:24:00+08:00",
    version: 1,
  },
  {
    id: MOCK_ROLE_IDS.annotator,
    key: "annotator",
    name: "数据标注员",
    description: "负责查看项目与执行数据标注任务",
    enabled: true,
    permission_codes: DEFAULT_ROLE_PERMISSIONS.annotator,
    member_count: 0,
    system: true,
    created_at: "2026-12-02T14:24:00+08:00",
    version: 1,
  },
];

export const MOCK_USERS: SystemUser[] = [
  {
    member_id: 11,
    user_id: 1,
    email: "annotator.wang@mzs.local",
    display_name: "王质检",
    enabled: true,
    role_ids: [],
    created_at: "2026-12-07T11:07:00+08:00",
    version: 1,
  },
  {
    member_id: 12,
    user_id: 2,
    email: "annotator.li@mzs.local",
    display_name: "李标注",
    enabled: true,
    role_ids: [],
    created_at: "2026-12-07T11:07:00+08:00",
    version: 1,
  },
  {
    member_id: 13,
    user_id: 3,
    email: "admin@mzs.local",
    display_name: "王十九",
    enabled: true,
    role_ids: [MOCK_ROLE_IDS.admin],
    created_at: "2026-11-16T10:51:00+08:00",
    version: 1,
  },
];

/** 模型仓库：形态对齐截图 04，数值仅用于可见路径。 */
export const MOCK_MODELS: ModelEndpoint[] = [
  {
    id: 11,
    name: "YOLOv11n 目标检测模型（无 GPU · ONNX 跨平台）",
    endpoint: "http://127.0.0.1:9091",
    adapter: "native_v1",
    model_key: "yolo11n-detect",
    model_version: "yolo11n-onnx (cpu)",
    runtime: { provider: "onnxruntime", device: "cpu", arch: "x86_64" },
    capabilities: {
      modalities: ["image"],
      control_types: ["RectangleLabels", "PolygonLabels", "Choices"],
      modes: ["batch", "interactive"],
    },
    health: "healthy",
    checked_at: "2026-12-15T10:24:00+08:00",
    latency_ms: 120,
    bound_project_count: 1,
    enabled: true,
    version: 3,
  },
  {
    id: 12,
    name: "YOLOv11n 目标检测模型（GPU · CUDA）",
    endpoint: "http://127.0.0.1:9090",
    adapter: "native_v1",
    model_key: "yolo11n-detect-cuda",
    model_version: "yolo11n-opencv (cpu)",
    runtime: { provider: "opencv", device: "cpu", arch: "x86_64" },
    capabilities: {
      modalities: ["image"],
      control_types: ["RectangleLabels", "PolygonLabels", "Choices"],
      modes: ["batch", "interactive"],
    },
    health: "healthy",
    checked_at: "2026-12-15T10:22:00+08:00",
    latency_ms: 86,
    bound_project_count: 0,
    enabled: true,
    version: 2,
  },
  {
    id: 13,
    name: "Qwen2.5-VL 多模态模型（连接已失效）",
    endpoint: "http://127.0.0.1:9092",
    adapter: "ls_ml",
    model_key: "qwen2.5-vl",
    model_version: "qwen2.5-vl-7b",
    runtime: null,
    capabilities: {
      modalities: ["image", "text"],
      control_types: ["Choices", "TextArea"],
      modes: ["batch"],
    },
    health: "stale",
    checked_at: "2026-12-10T08:40:00+08:00",
    latency_ms: null,
    bound_project_count: 0,
    enabled: true,
    version: 4,
  },
  {
    id: 14,
    name: "旧版语音转写模型（已停用）",
    endpoint: "http://127.0.0.1:9093",
    adapter: "ls_ml",
    model_key: "whisper-base",
    model_version: "whisper-base-1",
    runtime: { provider: "onnxruntime", device: "cpu", arch: "x86_64" },
    capabilities: {
      modalities: ["audio"],
      control_types: ["TextArea"],
      modes: ["batch"],
    },
    health: "unhealthy",
    checked_at: "2026-12-08T07:15:00+08:00",
    latency_ms: 320,
    bound_project_count: 0,
    enabled: false,
    version: 5,
  },
];

/** 项目可用的导出格式（来自原生转换能力探测）。 */
export const MOCK_DELIVERY_FORMATS: Record<number, DeliveryFormat[]> = {
  45: [
    { key: "JSON", includes_media: false, enabled: true },
    { key: "CSV", includes_media: false, enabled: true },
    { key: "YOLO", includes_media: false, enabled: true },
    { key: "YOLO_WITH_IMAGES", includes_media: true, enabled: true },
  ],
  40: [
    { key: "JSON", includes_media: false, enabled: true },
    { key: "ASR_MANIFEST", includes_media: true, enabled: true },
  ],
  43: [
    { key: "JSON", includes_media: false, enabled: true },
    { key: "CSV", includes_media: false, enabled: true },
  ],
};

const deliveryJobId = (number: string) =>
  `00000000-0000-4000-8000-${String(Number(number.replace("DL-", ""))).padStart(12, "0")}`;

/** 交付记录：形态对齐截图 08。 */
export const MOCK_DELIVERIES: Delivery[] = [
  {
    id: "00000000-0000-4000-8000-000000000032",
    number: "DL-032",
    name: "verify4-ASR_MANIFEST",
    project_id: 40,
    format: "ASR_MANIFEST",
    task_count: 4,
    status: "succeeded",
    snapshot_status: "available",
    captured_at: "2026-12-11T17:20:00+08:00",
    job_id: deliveryJobId("DL-032"),
    created_at: "2026-12-11T17:18:00+08:00",
  },
  {
    id: "00000000-0000-4000-8000-000000000031",
    number: "DL-031",
    name: "verify3-ASR_MANIFEST",
    project_id: 40,
    format: "ASR_MANIFEST",
    task_count: 4,
    status: "succeeded",
    snapshot_status: "available",
    captured_at: "2026-12-11T17:05:00+08:00",
    job_id: deliveryJobId("DL-031"),
    created_at: "2026-12-11T17:03:00+08:00",
  },
  {
    id: "00000000-0000-4000-8000-000000000030",
    number: "DL-030",
    name: "verify3-YOLO_WITH_IMAGES",
    project_id: 45,
    format: "YOLO_WITH_IMAGES",
    task_count: 4,
    status: "succeeded",
    snapshot_status: "available",
    captured_at: "2026-12-11T16:40:00+08:00",
    job_id: deliveryJobId("DL-030"),
    created_at: "2026-12-11T16:38:00+08:00",
  },
  {
    id: "00000000-0000-4000-8000-000000000029",
    number: "DL-029",
    name: "verify2-ASR_MANIFEST",
    project_id: 40,
    format: "ASR_MANIFEST",
    task_count: 4,
    status: "running",
    snapshot_status: "not_captured",
    job_id: deliveryJobId("DL-029"),
    created_at: "2026-12-11T16:10:00+08:00",
  },
  {
    id: "00000000-0000-4000-8000-000000000028",
    number: "DL-028",
    name: "verify2-YOLO_WITH_IMAGES",
    project_id: 45,
    format: "YOLO_WITH_IMAGES",
    task_count: 4,
    status: "failed",
    snapshot_status: "expired",
    captured_at: "2026-12-11T15:02:00+08:00",
    job_id: deliveryJobId("DL-028"),
    created_at: "2026-12-11T15:00:00+08:00",
  },
  {
    id: "00000000-0000-4000-8000-000000000027",
    number: "DL-027",
    name: "verify-asr",
    project_id: 40,
    format: "ASR_MANIFEST",
    task_count: 4,
    status: "queued",
    snapshot_status: "not_captured",
    job_id: deliveryJobId("DL-027"),
    created_at: "2026-12-11T14:26:00+08:00",
  },
];

/** 任务中心：预标注 / 交付 / 维护三类（contracts/jobs-and-errors.md 的状态机）。 */
export const MOCK_JOBS: Job[] = [
  {
    id: "00000000-0000-4000-8000-000000000011",
    number: "PL-011",
    kind: "prelabel",
    project_id: 45,
    title: "未标注任务批量预标注",
    state: "queued",
    progress: { total: 12, processed: 0, succeeded: 0, failed: 0, skipped: 0, phase: "inference" },
    created_at: "2026-12-15T09:40:00+08:00",
    updated_at: "2026-12-15T09:40:00+08:00",
    version: 2,
    allowed_actions: ["pause", "cancel"],
  },
  {
    id: "00000000-0000-4000-8000-000000000012",
    number: "PL-012",
    kind: "prelabel",
    project_id: 45,
    title: "含已标注任务的全量预测",
    state: "partial_failed",
    progress: { total: 8, processed: 8, succeeded: 6, failed: 2, skipped: 0, phase: "inference" },
    created_at: "2026-12-15T08:12:00+08:00",
    updated_at: "2026-12-15T08:30:00+08:00",
    version: 3,
    allowed_actions: ["retry", "dismiss"],
    error_code: "UPSTREAM_TEMPORARY",
    result_ref: { type: "project", id: 45 },
  },
  {
    id: "00000000-0000-4000-8000-000000000013",
    number: "PL-013",
    kind: "prelabel",
    project_id: 43,
    title: "暂停等待人工复核",
    state: "paused",
    progress: { total: 6, processed: 3, succeeded: 3, failed: 0, skipped: 0, phase: "inference" },
    created_at: "2026-12-14T19:02:00+08:00",
    updated_at: "2026-12-14T19:20:00+08:00",
    version: 3,
    allowed_actions: ["resume", "cancel"],
  },
  {
    id: deliveryJobId("DL-032"),
    number: "DL-032",
    kind: "delivery",
    project_id: 40,
    title: "verify4-ASR_MANIFEST",
    state: "succeeded",
    snapshot_status: "available",
    progress: { total: 4, processed: 4, succeeded: 4, failed: 0, skipped: 0, phase: "publish" },
    created_at: "2026-12-11T17:18:00+08:00",
    updated_at: "2026-12-11T17:22:00+08:00",
    version: 4,
    allowed_actions: ["dismiss"],
    result_ref: { type: "delivery", id: "00000000-0000-4000-8000-000000000032" },
  },
  {
    id: deliveryJobId("DL-031"),
    number: "DL-031",
    kind: "delivery",
    project_id: 40,
    title: "verify3-ASR_MANIFEST",
    state: "succeeded",
    snapshot_status: "available",
    progress: { total: 4, processed: 4, succeeded: 4, failed: 0, skipped: 0, phase: "publish" },
    created_at: "2026-12-11T17:03:00+08:00",
    updated_at: "2026-12-11T17:07:00+08:00",
    version: 3,
    allowed_actions: ["dismiss"],
    result_ref: { type: "delivery", id: "00000000-0000-4000-8000-000000000031" },
  },
  {
    id: deliveryJobId("DL-030"),
    number: "DL-030",
    kind: "delivery",
    project_id: 45,
    title: "verify3-YOLO_WITH_IMAGES",
    state: "succeeded",
    snapshot_status: "available",
    progress: { total: 4, processed: 4, succeeded: 4, failed: 0, skipped: 0, phase: "publish" },
    created_at: "2026-12-11T16:38:00+08:00",
    updated_at: "2026-12-11T16:42:00+08:00",
    version: 3,
    allowed_actions: ["dismiss"],
    result_ref: { type: "delivery", id: "00000000-0000-4000-8000-000000000030" },
  },
  {
    id: deliveryJobId("DL-029"),
    number: "DL-029",
    kind: "delivery",
    project_id: 40,
    title: "verify2-ASR_MANIFEST",
    state: "running",
    snapshot_status: "not_captured",
    progress: { total: 4, processed: 2, succeeded: 2, failed: 0, skipped: 0, phase: "convert" },
    created_at: "2026-12-11T16:10:00+08:00",
    updated_at: "2026-12-11T16:14:00+08:00",
    version: 2,
    allowed_actions: ["cancel"],
    result_ref: { type: "delivery", id: "00000000-0000-4000-8000-000000000029" },
  },
  {
    id: deliveryJobId("DL-028"),
    number: "DL-028",
    kind: "delivery",
    project_id: 45,
    title: "verify2-YOLO_WITH_IMAGES",
    state: "failed",
    snapshot_status: "expired",
    progress: { total: 4, processed: 0, succeeded: 0, failed: 4, skipped: 0, phase: "snapshot" },
    created_at: "2026-12-11T15:00:00+08:00",
    updated_at: "2026-12-11T15:06:00+08:00",
    version: 4,
    allowed_actions: ["dismiss"],
    error_code: "SNAPSHOT_EXPIRED",
    result_ref: { type: "delivery", id: "00000000-0000-4000-8000-000000000028" },
  },
  {
    id: deliveryJobId("DL-027"),
    number: "DL-027",
    kind: "delivery",
    project_id: 40,
    title: "verify-asr",
    state: "queued",
    snapshot_status: "not_captured",
    progress: { total: 4, processed: 0, succeeded: 0, failed: 0, skipped: 0, phase: "snapshot" },
    created_at: "2026-12-11T14:26:00+08:00",
    updated_at: "2026-12-11T14:26:00+08:00",
    version: 1,
    allowed_actions: ["cancel"],
    result_ref: { type: "delivery", id: "00000000-0000-4000-8000-000000000027" },
  },
  {
    id: "00000000-0000-4000-8000-000000000091",
    number: "MT-031",
    kind: "maintenance",
    project_id: 45,
    title: "清理历史预测",
    state: "running",
    progress: { total: 8, processed: 3, succeeded: 3, failed: 0, skipped: 0, phase: "purge" },
    created_at: "2026-12-15T07:30:00+08:00",
    updated_at: "2026-12-15T07:44:00+08:00",
    version: 4,
    allowed_actions: [],
  },
];

export const MOCK_MENUS: MenuNode[] = DEFAULT_MENU_TREE;

/** 当前登录成员的访问信息；权限只来自已分配角色，无角色即空权限。 */
export const MOCK_ACCESS: AccessInfo = {
  organization_id: MOCK_ORG_ID,
  user_id: 3,
  permissions: [...PERMISSION_CODES],
  menu_tree: DEFAULT_MENU_TREE,
  access_version: 1,
};
