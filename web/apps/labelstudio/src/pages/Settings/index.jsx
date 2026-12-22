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
import { useI18n } from "@humansignal/core/lib/i18n";
import { settingsTitle } from "./titles";
import "./settings.prefix.css";

export const MenuLayout = ({ children, ...routeProps }) => {
  useI18n();
  return (
    <SidebarMenu
      menuItems={[
        GeneralSettings,
        LabelingSettings,
        AnnotationSettings,
        MachineLearningSettings,
        PredictionsSettings,
        StorageSettings,
        WebhookPage,
        DangerZone,
      ]
        .filter(Boolean)
        .map((page) => ({
          ...page,
          title: typeof page.title === "function" ? page.title() : settingsTitle(page.title ?? page.menuItem),
        }))}
      path={routeProps.match.url}
      children={children}
    />
  );
};

const localizedRoute = ({ title, ...route }) => ({ ...route, title: () => settingsTitle(title) });
const localizedPage = (component) => localizedRoute({ ...component, component });

const pages = {
  AnnotationSettings: localizedPage(AnnotationSettings),
  LabelingSettings,
  MachineLearningSettings: localizedPage(MachineLearningSettings),
  PredictionsSettings: localizedPage(PredictionsSettings),
  StorageSettings: localizedPage(StorageSettings),
  WebhookPage: localizedRoute(WebhookPage),
  DangerZone: localizedPage(DangerZone),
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
