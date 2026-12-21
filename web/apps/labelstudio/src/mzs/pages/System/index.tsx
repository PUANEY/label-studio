/**
 * 系统管理路由：/system/users、/system/roles、/system/menus。
 * 面包屑由父级 title（系统管理）+ 子级 title 组成；无权限时页面自身渲染无权限态。
 */

import { Redirect } from "react-router";
import { t } from "../../i18n";
import { SystemMenusPage } from "./SystemMenusPage";
import { SystemRolesPage } from "./SystemRolesPage";
import { SystemUsersPage } from "./SystemUsersPage";

export const SystemPage = {
  path: "/system",
  title: () => t("system.title"),
  exact: true,
  component: () => <Redirect to="/system/users" />,
  pages: {
    users: {
      path: "/users",
      exact: true,
      title: () => t("system.users.title"),
      component: SystemUsersPage,
    },
    roles: {
      path: "/roles",
      exact: true,
      title: () => t("system.roles.title"),
      component: SystemRolesPage,
    },
    menus: {
      path: "/menus",
      exact: true,
      title: () => t("system.menus.title"),
      component: SystemMenusPage,
    },
  },
};

export { SystemUsersPage, SystemRolesPage, SystemMenusPage };
