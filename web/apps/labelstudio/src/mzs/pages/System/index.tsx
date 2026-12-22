/**
 * 系统管理路由：/system/users、/system/roles、/system/menus。
 * 面包屑由父级 title（系统管理）+ 子级 title 组成；无权限时页面自身渲染无权限态。
 */

import { Redirect } from "react-router";
import { NoPermissionState, LoadingState } from "../../components/StateViews";
import { usePermissions } from "../../api/hooks";
import type { ComponentType } from "react";
import { t } from "../../i18n";
import { SystemMenusPage } from "./SystemMenusPage";
import { SystemRolesPage } from "./SystemRolesPage";
import { SystemUsersPage } from "./SystemUsersPage";

const pages = {
  users: { permission: "system.users.manage", component: SystemUsersPage },
  roles: { permission: "system.roles.manage", component: SystemRolesPage },
  menus: { permission: "system.menus.manage", component: SystemMenusPage },
};

const gateSystemPage = (permission: string, Page: ComponentType) => {
  return function SystemRoute() {
    const { access, has, isLoading } = usePermissions();
    if (isLoading) return <LoadingState />;
    if (!has(permission)) return <NoPermissionState />;
    return <Page key={`${access?.organization_id}:${access?.user_id}`} />;
  };
};

const SystemLanding = () => {
  const { has, isLoading } = usePermissions();
  if (isLoading) return <LoadingState />;
  const permitted = Object.entries(pages).find(([, page]) => has(page.permission));
  return permitted ? <Redirect to={`/system/${permitted[0]}`} /> : <NoPermissionState />;
};

export const SystemPage = {
  path: "/system",
  title: () => t("system.title"),
  exact: true,
  component: SystemLanding,
  pages: {
    users: {
      path: "/users",
      exact: true,
      title: () => t("system.users.title"),
      component: gateSystemPage(pages.users.permission, pages.users.component),
    },
    roles: {
      path: "/roles",
      exact: true,
      title: () => t("system.roles.title"),
      component: gateSystemPage(pages.roles.permission, pages.roles.component),
    },
    menus: {
      path: "/menus",
      exact: true,
      title: () => t("system.menus.title"),
      component: gateSystemPage(pages.menus.permission, pages.menus.component),
    },
  },
};

export { SystemUsersPage, SystemRolesPage, SystemMenusPage };
