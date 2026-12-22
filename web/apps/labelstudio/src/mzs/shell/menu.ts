/**
 * 菜单树构建与图标映射。菜单只控制展示：服务端只下发可见项，前端不再按权限二次过滤。
 */

import type { ComponentType } from "react";
import {
  ArchiveIcon,
  BrainIcon,
  CpuIcon,
  CubeIcon,
  DatabaseIcon,
  DownloadSimpleIcon,
  FolderIcon,
  FolderOpenIcon,
  GearIcon,
  ListChecksIcon,
  PackageIcon,
  ShieldCheckIcon,
  SquaresFourIcon,
  UsersIcon,
} from "@phosphor-icons/react";
import type { MenuNode } from "../types";
import { ROUTES } from "../access/catalog";

export interface MenuTreeNode extends MenuNode {
  children: MenuTreeNode[];
}

export const buildMenuTree = (nodes: MenuNode[]): MenuTreeNode[] => {
  const byId = new Map<number, MenuTreeNode>();
  for (const node of nodes) byId.set(node.id, { ...node, children: [] });

  const roots: MenuTreeNode[] = [];
  for (const node of byId.values()) {
    const parent = node.parent_id ? byId.get(node.parent_id) : undefined;
    if (parent) parent.children.push(node);
    else roots.push(node);
  }

  const sort = (list: MenuTreeNode[]) => {
    list.sort((a, b) => a.order - b.order || a.id - b.id);
    for (const item of list) sort(item.children);
  };
  sort(roots);

  return roots;
};

/** 侧边栏只展示目录与页面；按钮级节点由页面自身按权限控制。 */
export const isNavigable = (node: MenuNode) => node.type === "page" || node.type === "directory";

export const getRoutePath = (node: MenuNode): string | null => {
  if (!node.route_key) return null;
  return ROUTES[node.route_key]?.path ?? null;
};

export const isRouteAvailable = (node: MenuNode): boolean => {
  if (!node.route_key) return false;
  return ROUTES[node.route_key]?.available === true;
};

const ICONS: Record<string, ComponentType<{ className?: string }>> = {
  home: SquaresFourIcon,
  data: DatabaseIcon,
  projects: FolderOpenIcon,
  model_management: CpuIcon,
  models: CubeIcon,
  model_registry: BrainIcon,
  delivery_management: PackageIcon,
  deliveries: ArchiveIcon,
  delivery_center: DownloadSimpleIcon,
  system: GearIcon,
  system_users: UsersIcon,
  system_roles: ShieldCheckIcon,
  system_menus: ListChecksIcon,
};

export const getMenuIcon = (node: MenuNode): ComponentType<{ className?: string }> =>
  ICONS[node.key] ?? ICONS[node.route_key ?? ""] ?? FolderIcon;

/** 路径与菜单项的匹配：首页只精确匹配，其余允许子路径（如 /projects/12/data）。 */
export const isPathActive = (pathname: string, path: string): boolean => {
  if (path === "/") return pathname === "/";
  return pathname === path || pathname.startsWith(`${path}/`);
};
