/**
 * 数据集交付中心路由（/deliveries）。
 * 面包屑标题取自中英字典；页面自身的权限态由页面渲染。
 */

import { t } from "../../i18n";
import { DeliveryCenterPage } from "./DeliveryCenterPage";

export const DeliveryCenterRoute = {
  path: "/deliveries",
  title: () => t("deliveries.title"),
  component: DeliveryCenterPage,
};

export { DeliveryCenterPage };
