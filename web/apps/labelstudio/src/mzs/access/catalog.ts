/**
 * 权限目录、路由白名单与默认菜单树。
 *
 * - 权限码与角色默认权限来自 docs/maizhishu/contracts/permissions.yaml（冻结口径），是静态白名单：
 *   动态菜单不能创造权限码。
 * - 角色授权树只用于展示层级，提交时只发 permission code（不依赖菜单节点是否可见）。
 * - route_key 是菜单到站内路由的静态映射（permissions.yaml 的 route_keys），页面/按钮节点不允许写脚本或外链。
 */

import type { MenuNode, PermissionCatalogNode } from "../types";

/** permissions.yaml 的 codes。 */
export const PERMISSION_CODES = [
  "dashboard.view",
  "projects.view",
  "projects.create",
  "projects.change",
  "projects.delete",
  "projects.purge",
  "tasks.view",
  "tasks.create",
  "tasks.change",
  "tasks.delete",
  "tasks.bulk_delete",
  "annotations.view",
  "annotations.create",
  "annotations.change",
  "annotations.delete",
  "predictions.view",
  "predictions.manage",
  "prelabel.run",
  "prelabel.manage",
  "prelabel.auto_accept",
  "models.view",
  "models.manage",
  "models.bind",
  "deliveries.view",
  "deliveries.create",
  "deliveries.download",
  "deliveries.manage",
  "jobs.view",
  "storages.manage",
  "system.users.manage",
  "system.roles.manage",
  "system.menus.manage",
] as const;

export type PermissionCode = (typeof PERMISSION_CODES)[number];

const PERMISSION_CODE_SET: ReadonlySet<string> = new Set(PERMISSION_CODES);

export const isPermissionCode = (value: unknown): value is PermissionCode =>
  typeof value === "string" && PERMISSION_CODE_SET.has(value);

/** 权限码的中文展示名（permissions.yaml）。 */
const PERMISSION_LABELS: Record<PermissionCode, string> = {
  "dashboard.view": "首页统计",
  "projects.view": "查看项目",
  "projects.create": "创建项目",
  "projects.change": "编辑项目设置",
  "projects.delete": "删除项目",
  "projects.purge": "确认并执行整项目危险清理",
  "tasks.view": "查看任务",
  "tasks.create": "导入或建任务",
  "tasks.change": "编辑任务",
  "tasks.delete": "单条删除任务",
  "tasks.bulk_delete": "删除明确选中的多个任务",
  "annotations.view": "查看可见标注",
  "annotations.create": "创建标注或本人草稿",
  "annotations.change": "修改标注或本人草稿",
  "annotations.delete": "删除标注或草稿",
  "predictions.view": "查看预测",
  "predictions.manage": "管理预测",
  "prelabel.run": "发起和处置人工预标注 Job",
  "prelabel.manage": "配置预标注策略",
  "prelabel.auto_accept": "配置自动采纳",
  "models.view": "查看模型",
  "models.manage": "管理接入和探测",
  "models.bind": "绑定项目",
  "deliveries.view": "查看交付",
  "deliveries.create": "创建交付",
  "deliveries.download": "下载交付或原生导出文件",
  "deliveries.manage": "处置交付及 Job",
  "jobs.view": "查看和隐藏自己面板中的可见 Job",
  "storages.manage": "管理和同步存储",
  "system.users.manage": "管理本组织成员与邀请",
  "system.roles.manage": "管理本组织角色与权限",
  "system.menus.manage": "管理本组织菜单",
};

const PERMISSION_LABELS_EN: Record<PermissionCode, string> = {
  "dashboard.view": "View dashboard",
  "projects.view": "View projects",
  "projects.create": "Create projects",
  "projects.change": "Edit project settings",
  "projects.delete": "Delete projects",
  "projects.purge": "Confirm and run project purge",
  "tasks.view": "View tasks",
  "tasks.create": "Import or create tasks",
  "tasks.change": "Edit tasks",
  "tasks.delete": "Delete a single task",
  "tasks.bulk_delete": "Delete explicitly selected tasks",
  "annotations.view": "View visible annotations",
  "annotations.create": "Create annotations or own drafts",
  "annotations.change": "Change annotations or own drafts",
  "annotations.delete": "Delete annotations or drafts",
  "predictions.view": "View predictions",
  "predictions.manage": "Manage predictions",
  "prelabel.run": "Run and control manual prelabeling jobs",
  "prelabel.manage": "Configure prelabeling policy",
  "prelabel.auto_accept": "Configure auto accept",
  "models.view": "View models",
  "models.manage": "Manage endpoints and probes",
  "models.bind": "Bind models to projects",
  "deliveries.view": "View deliveries",
  "deliveries.create": "Create deliveries",
  "deliveries.download": "Download deliveries or native exports",
  "deliveries.manage": "Control deliveries and jobs",
  "jobs.view": "View and hide visible jobs",
  "storages.manage": "Manage and sync storages",
  "system.users.manage": "Manage organization members and invites",
  "system.roles.manage": "Manage organization roles and permissions",
  "system.menus.manage": "Manage organization menus",
};

const leaf = (code: PermissionCode): PermissionCatalogNode => ({
  code,
  title_zh: PERMISSION_LABELS[code],
  title_en: PERMISSION_LABELS_EN[code],
});

/** 角色授权树的展示层级（对照截图 12）。 */
export const PERMISSION_CATALOG: PermissionCatalogNode[] = [
  { code: null, title_zh: "首页", title_en: "Home", children: [leaf("dashboard.view")] },
  {
    code: null,
    title_zh: "数据接入",
    title_en: "Data",
    children: [
      {
        code: "projects.view",
        title_zh: PERMISSION_LABELS["projects.view"],
        title_en: PERMISSION_LABELS_EN["projects.view"],
        children: [
          leaf("projects.create"),
          leaf("projects.change"),
          leaf("projects.delete"),
          leaf("projects.purge"),
          leaf("tasks.view"),
          leaf("tasks.create"),
          leaf("tasks.change"),
          leaf("tasks.delete"),
          leaf("tasks.bulk_delete"),
          leaf("annotations.view"),
          leaf("annotations.create"),
          leaf("annotations.change"),
          leaf("annotations.delete"),
          leaf("predictions.view"),
          leaf("predictions.manage"),
          leaf("prelabel.run"),
          leaf("prelabel.manage"),
          leaf("prelabel.auto_accept"),
          leaf("storages.manage"),
        ],
      },
    ],
  },
  {
    code: null,
    title_zh: "模型管理",
    title_en: "Models",
    children: [
      {
        code: "models.view",
        title_zh: PERMISSION_LABELS["models.view"],
        title_en: PERMISSION_LABELS_EN["models.view"],
        children: [leaf("models.manage"), leaf("models.bind")],
      },
    ],
  },
  {
    code: null,
    title_zh: "数据集交付",
    title_en: "Delivery",
    children: [
      {
        code: "deliveries.view",
        title_zh: PERMISSION_LABELS["deliveries.view"],
        title_en: PERMISSION_LABELS_EN["deliveries.view"],
        children: [leaf("deliveries.create"), leaf("deliveries.download"), leaf("deliveries.manage")],
      },
    ],
  },
  {
    code: null,
    title_zh: "任务中心",
    title_en: "Jobs",
    children: [leaf("jobs.view")],
  },
  {
    code: null,
    title_zh: "系统管理",
    title_en: "System",
    children: [leaf("system.users.manage"), leaf("system.roles.manage"), leaf("system.menus.manage")],
  },
];

/** 目录树里所有可提交的权限码（扁平化）。 */
export const flattenCatalogCodes = (nodes: PermissionCatalogNode[] = PERMISSION_CATALOG): string[] =>
  nodes
    .flatMap((node) => [node.code, ...(node.children ? flattenCatalogCodes(node.children) : [])])
    .filter((code): code is string => !!code);

export interface RouteDefinition {
  path: string;
  /** 页面尚未接入时为 false：侧边栏渲染为禁用项，不产生死链。 */
  available: boolean;
}

/** route_key 静态白名单（permissions.yaml 的 route_keys）。 */
export const ROUTES: Record<string, RouteDefinition> = {
  home: { path: "/", available: true },
  projects: { path: "/projects", available: true },
  models: { path: "/models", available: true },
  deliveries: { path: "/deliveries", available: true },
  system_users: { path: "/system/users", available: true },
  system_roles: { path: "/system/roles", available: true },
  system_menus: { path: "/system/menus", available: true },
};

export const ROUTE_KEYS = Object.keys(ROUTES);

export const isRouteKey = (value: unknown): value is string => typeof value === "string" && value in ROUTES;

const node = (input: Omit<MenuNode, "enabled" | "version" | "system">): MenuNode => ({
  ...input,
  enabled: true,
  version: 1,
  // 内置菜单：不可删除、不可停用（三金拍板，契约补充字段）。
  system: true,
});

/**
 * 默认菜单树：后端未接通时由 mock 下发，也用作「菜单管理」页的初始数据。
 * 结构与截图 01/10–13 的导航一致。
 */
export const DEFAULT_MENU_TREE: MenuNode[] = [
  node({
    id: 1,
    type: "page",
    key: "home",
    parent_id: null,
    title_zh: "首页",
    title_en: "Home",
    route_key: "home",
    permission: "dashboard.view",
    order: 10,
  }),
  node({
    id: 2,
    type: "directory",
    key: "data",
    parent_id: null,
    title_zh: "数据接入",
    title_en: "Data",
    route_key: null,
    permission: null,
    order: 20,
  }),
  node({
    id: 3,
    type: "page",
    key: "projects",
    parent_id: 2,
    title_zh: "项目",
    title_en: "Projects",
    route_key: "projects",
    permission: "projects.view",
    order: 21,
  }),
  node({
    id: 4,
    type: "button",
    key: "projects.create",
    parent_id: 3,
    title_zh: "新建项目",
    title_en: "Create project",
    route_key: null,
    permission: "projects.create",
    order: 211,
  }),
  node({
    id: 5,
    type: "button",
    key: "projects.change",
    parent_id: 3,
    title_zh: "编辑项目",
    title_en: "Edit project",
    route_key: null,
    permission: "projects.change",
    order: 212,
  }),
  node({
    id: 6,
    type: "button",
    key: "projects.delete",
    parent_id: 3,
    title_zh: "删除项目",
    title_en: "Delete project",
    route_key: null,
    permission: "projects.delete",
    order: 213,
  }),
  node({
    id: 7,
    type: "button",
    key: "tasks.view",
    parent_id: 3,
    title_zh: "查看任务",
    title_en: "View tasks",
    route_key: null,
    permission: "tasks.view",
    order: 214,
  }),
  node({
    id: 8,
    type: "button",
    key: "tasks.create",
    parent_id: 3,
    title_zh: "创建任务",
    title_en: "Create tasks",
    route_key: null,
    permission: "tasks.create",
    order: 215,
  }),
  node({
    id: 9,
    type: "button",
    key: "tasks.change",
    parent_id: 3,
    title_zh: "编辑任务",
    title_en: "Edit tasks",
    route_key: null,
    permission: "tasks.change",
    order: 216,
  }),
  node({
    id: 10,
    type: "button",
    key: "tasks.delete",
    parent_id: 3,
    title_zh: "删除任务",
    title_en: "Delete tasks",
    route_key: null,
    permission: "tasks.delete",
    order: 217,
  }),
  node({
    id: 11,
    type: "button",
    key: "annotations.view",
    parent_id: 3,
    title_zh: "查看标注",
    title_en: "View annotations",
    route_key: null,
    permission: "annotations.view",
    order: 218,
  }),
  node({
    id: 12,
    type: "button",
    key: "annotations.create",
    parent_id: 3,
    title_zh: "创建标注",
    title_en: "Create annotations",
    route_key: null,
    permission: "annotations.create",
    order: 219,
  }),
  node({
    id: 13,
    type: "directory",
    key: "model_management",
    parent_id: null,
    title_zh: "模型管理",
    title_en: "Models",
    route_key: null,
    permission: null,
    order: 30,
  }),
  node({
    id: 14,
    type: "page",
    key: "model_registry",
    parent_id: 13,
    title_zh: "模型仓库",
    title_en: "Model registry",
    route_key: "models",
    permission: "models.view",
    order: 31,
  }),
  node({
    id: 15,
    type: "directory",
    key: "delivery_management",
    parent_id: null,
    title_zh: "数据集交付",
    title_en: "Delivery",
    route_key: null,
    permission: null,
    order: 40,
  }),
  node({
    id: 16,
    type: "page",
    key: "delivery_center",
    parent_id: 15,
    title_zh: "交付中心",
    title_en: "Delivery center",
    route_key: "deliveries",
    permission: "deliveries.view",
    order: 41,
  }),
  node({
    id: 17,
    type: "directory",
    key: "system",
    parent_id: null,
    title_zh: "系统管理",
    title_en: "System",
    route_key: null,
    permission: null,
    order: 90,
  }),
  node({
    id: 18,
    type: "page",
    key: "system_users",
    parent_id: 17,
    title_zh: "用户管理",
    title_en: "Users",
    route_key: "system_users",
    permission: "system.users.manage",
    order: 91,
  }),
  node({
    id: 19,
    type: "page",
    key: "system_roles",
    parent_id: 17,
    title_zh: "角色管理",
    title_en: "Roles",
    route_key: "system_roles",
    permission: "system.roles.manage",
    order: 92,
  }),
  node({
    id: 20,
    type: "page",
    key: "system_menus",
    parent_id: 17,
    title_zh: "菜单管理",
    title_en: "Menus",
    route_key: "system_menus",
    permission: "system.menus.manage",
    order: 93,
  }),
];

/** 内置角色的默认权限（permissions.yaml 的 roles）。 */
export const DEFAULT_ROLE_PERMISSIONS: Record<string, string[]> = {
  admin: [...PERMISSION_CODES],
  manager: [
    "dashboard.view",
    "projects.view",
    "projects.create",
    "projects.change",
    "projects.delete",
    "tasks.view",
    "tasks.create",
    "tasks.change",
    "tasks.delete",
    "annotations.view",
    "annotations.create",
    "annotations.change",
    "annotations.delete",
    "predictions.view",
    "predictions.manage",
    "prelabel.run",
    "prelabel.manage",
    "models.view",
    "models.bind",
    "deliveries.view",
    "deliveries.create",
    "deliveries.download",
    "deliveries.manage",
    "jobs.view",
    "storages.manage",
  ],
  annotator: [
    "dashboard.view",
    "projects.view",
    "tasks.view",
    "annotations.view",
    "annotations.create",
    "annotations.change",
    "predictions.view",
  ],
};
