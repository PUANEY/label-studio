import { DEFAULT_MENU_TREE } from "../access/catalog";
import type { MenuNode } from "../types";
import {
  buildMenuTree,
  buildSidebarTree,
  getMenuIcon,
  getRoutePath,
  isPathActive,
  isNavigable,
  isRouteAvailable,
} from "./menu";

describe("mzs sidebar menu", () => {
  const tree = buildMenuTree(DEFAULT_MENU_TREE);

  it("nests pages under their directory and sorts siblings by order", () => {
    const roots = tree.map((node) => node.key);

    expect(roots).toEqual(["home", "data", "model_management", "delivery_management", "system"]);

    const system = tree.find((node) => node.key === "system");
    expect(system?.children.map((child) => child.key)).toEqual(["system_users", "system_roles", "system_menus"]);
  });

  it("groups authorized legacy pages without adding unauthorized pages or duplicating existing groups", () => {
    const legacy = DEFAULT_MENU_TREE.filter((node) => ["home", "projects", "system"].includes(node.key)).map(
      (node) => ({ ...node, parent_id: null }),
    );
    const sidebar = buildSidebarTree(legacy);
    expect(sidebar.map((node) => node.key)).toEqual(["home", "data", "system"]);
    expect(sidebar[1].children.map((node) => node.key)).toEqual(["projects"]);
    expect(buildSidebarTree(DEFAULT_MENU_TREE).map((node) => node.key)).toEqual(tree.map((node) => node.key));
  });

  it("uses a distinct semantic icon for every built-in sidebar node", () => {
    const keys = [
      "home",
      "data",
      "projects",
      "model_management",
      "models",
      "model_registry",
      "delivery_management",
      "deliveries",
      "delivery_center",
      "system",
      "system_users",
      "system_roles",
      "system_menus",
    ];
    const icons = keys.map((key) => getMenuIcon({ key } as MenuNode));
    expect(new Set(icons).size).toBe(keys.length);
  });

  it("maps route keys to in-app paths and marks unimplemented pages", () => {
    const users = DEFAULT_MENU_TREE.find((node) => node.key === "system_users");
    const delivery = DEFAULT_MENU_TREE.find((node) => node.key === "delivery_center");

    expect(users && getRoutePath(users)).toBe("/system/users");
    expect(users && isRouteAvailable(users)).toBe(true);
    // 交付中心已由 F3 接入，渲染为可点击的站内链接。
    expect(delivery && getRoutePath(delivery)).toBe("/deliveries");
    expect(delivery && isRouteAvailable(delivery)).toBe(true);
  });

  it("keeps button-level nodes out of the navigation", () => {
    const buttons = DEFAULT_MENU_TREE.filter((node) => node.type === "button");

    expect(buttons.length).toBeGreaterThan(0);
    expect(buttons.every((node) => !isNavigable(node))).toBe(true);
  });

  it("matches the home page exactly and other routes by prefix", () => {
    expect(isPathActive("/", "/")).toBe(true);
    expect(isPathActive("/projects", "/")).toBe(false);
    expect(isPathActive("/projects/12/data", "/projects")).toBe(true);
    expect(isPathActive("/system", "/system/users")).toBe(false);
  });
});
