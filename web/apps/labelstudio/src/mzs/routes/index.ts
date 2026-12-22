const projects = () => "/projects";
const project = (projectId: number) => `${projects()}/${projectId}`;
const projectData = (projectId: number, taskId?: number) =>
  `${project(projectId)}/data${taskId === undefined ? "" : `?task=${taskId}`}`;

export type LegacyProjectSettingsTab =
  | "labeling"
  | "annotation"
  | "ml"
  | "predictions"
  | "storage"
  | "webhooks"
  | "danger-zone";

export const mzsRoutes = {
  home: () => "/",
  projects,
  project,
  projectCreate: () => `${projects()}/create`,
  projectData,
  projectImport: (projectId: number) => `${projectData(projectId)}/import`,
  projectExport: (projectId: number) => `${projectData(projectId)}/export`,
  projectSettings: (projectId: number, tab?: LegacyProjectSettingsTab, search = "") =>
    `${project(projectId)}/settings${tab ? `/${tab}` : ""}${search && !search.startsWith("?") ? `?${search}` : search}`,
  deliveries: () => "/deliveries",
  models: () => "/models",
  tasks: () => "/tasks",
  system: () => "/system",
  system_users: () => "/system/users",
  system_roles: () => "/system/roles",
  system_menus: () => "/system/menus",
  account: () => "/user/account",
} as const;

export type MzsRouteKey = keyof typeof mzsRoutes;

export { readProjectSettingsQuery, writeProjectSettingsQuery, type ProjectSettingsQuery } from "./settingsQuery";
