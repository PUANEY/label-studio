/**
 * 定开域 mock fixture。数值与截图 01/10–13 的形态对齐，仅用于打通可见路径，不代表 SLA 或真实数据。
 * 与 docs/maizhishu/contracts/fixtures.yaml 的样本不同：后者是 QA 固定样本，本文件是前端可见路径的演示数据。
 */

import { DEFAULT_MENU_TREE, DEFAULT_ROLE_PERMISSIONS, PERMISSION_CODES } from "../../access/catalog";
import type { AccessInfo, MenuNode, Overview, ProjectSummary, SystemRole, SystemUser, TrendPoint } from "../../types";

/** 固定「今天」，让 14 日趋势与截图一致，不随运行日期漂移。 */
export const MOCK_TODAY = "2026-12-15";
export const MOCK_TIMEZONE = "Asia/Shanghai";
export const MOCK_ORG_ID = 1;

export const MOCK_PROJECTS: ProjectSummary[] = [
  {
    id: 45,
    title: "新项目 #45",
    description: "",
    color: null,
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
    color: null,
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
    color: null,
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
    color: null,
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
    color: null,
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
    color: null,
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
    color: null,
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

export const MOCK_MENUS: MenuNode[] = DEFAULT_MENU_TREE;

/** 当前登录成员的访问信息；权限只来自已分配角色，无角色即空权限。 */
export const MOCK_ACCESS: AccessInfo = {
  organization_id: MOCK_ORG_ID,
  user_id: 3,
  permissions: [...PERMISSION_CODES],
  menu_tree: DEFAULT_MENU_TREE,
  access_version: 1,
};
