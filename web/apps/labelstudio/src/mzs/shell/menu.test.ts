import { DEFAULT_MENU_TREE } from "../access/catalog";
import { buildMenuTree, getRoutePath, isPathActive, isNavigable, isRouteAvailable } from "./menu";

describe("mzs sidebar menu", () => {
  const tree = buildMenuTree(DEFAULT_MENU_TREE);

  it("nests pages under their directory and sorts siblings by order", () => {
    const roots = tree.map((node) => node.key);

    expect(roots).toEqual(["home", "data", "model_management", "delivery_management", "system"]);

    const system = tree.find((node) => node.key === "system");
    expect(system?.children.map((child) => child.key)).toEqual(["system_users", "system_roles", "system_menus"]);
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
