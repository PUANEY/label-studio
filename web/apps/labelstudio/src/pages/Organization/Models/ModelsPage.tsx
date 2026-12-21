import { useUpdatePageTitle } from "@humansignal/core";
import { t } from "../../../mzs/i18n";
import { ModelRegistryPage } from "../../../mzs/pages/Models/ModelRegistryPage";
import type { Page } from "../../types/Page";

/**
 * /models 路由：定开域的模型仓库（接入组织级推理服务、管理连通性与项目绑定）。
 * 菜单只控制展示，页面内的按钮按 models.view / manage / bind 权限显示。
 */
export const ModelsPage: Page = () => {
  useUpdatePageTitle(t("models.title"));

  return <ModelRegistryPage />;
};

ModelsPage.title = () => t("models.title");
ModelsPage.titleRaw = "模型仓库";
ModelsPage.path = "/models";
