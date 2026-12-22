import { SidebarMenu } from "../../components/SidebarMenu/SidebarMenu";
import { WebhookPage } from "../WebhookPage/WebhookPage";
import { DangerZone } from "./DangerZone";
import { GeneralSettings } from "./GeneralSettings";
import { AnnotationSettings } from "./AnnotationSettings";
import { LabelingSettings } from "./LabelingSettings";
import { MachineLearningSettings } from "./MachineLearningSettings/MachineLearningSettings";
import { PredictionsSettings } from "./PredictionsSettings/PredictionsSettings";
import { StorageSettings } from "./StorageSettings/StorageSettings";
import { ProjectSettingsAccess, ProjectSettingsPage } from "../../mzs/pages/Projects/ProjectSettingsPage";
import { useSettingsCopy } from "./settingsCopy";
import "./settings.prefix.css";

export const MenuLayout = ({ children, ...routeProps }) => {
  const copy = useSettingsCopy();
  const items = [
    [GeneralSettings, "常规"],
    [LabelingSettings, "标注界面"],
    [AnnotationSettings, "标注"],
    [MachineLearningSettings, "模型"],
    [PredictionsSettings, "预测"],
    [StorageSettings, "云存储"],
    [WebhookPage, "Webhook"],
    [DangerZone, "危险操作"],
  ];
  return (
    <SidebarMenu
      menuItems={items.map(([page, zh]) => ({ ...page, title: copy(page.title, zh) }))}
      path={routeProps.match.url}
      children={children}
    />
  );
};

const pages = {
  AnnotationSettings,
  LabelingSettings,
  MachineLearningSettings,
  PredictionsSettings,
  StorageSettings,
  WebhookPage,
  DangerZone,
};

const SettingsLayout = ({ children, ...routeProps }) => {
  if (routeProps.match.isExact) return children;

  const isStorage = /^\/storage\/?$/.test(routeProps.location.pathname.slice(routeProps.match.url.length));
  return (
    <ProjectSettingsAccess permission={isStorage ? "storages.manage" : "projects.change"}>
      <MenuLayout {...routeProps}>{children}</MenuLayout>
    </ProjectSettingsAccess>
  );
};

export const SettingsPage = {
  title: ProjectSettingsPage.title,
  path: ProjectSettingsPage.path,
  exact: true,
  layout: SettingsLayout,
  component: ProjectSettingsPage,
  pages,
};
