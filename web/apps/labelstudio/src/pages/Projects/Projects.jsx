import { Redirect } from "react-router-dom";
import { useParams as useRouterParams } from "react-router";
import { ProjectsListPage } from "../../mzs/pages/Projects/ProjectsListPage";
import { CreateProjectPage } from "../../mzs/pages/Projects/CreateProjectPage";
import { usePermissions } from "../../mzs/api/hooks";
import { LoadingState, NoPermissionState } from "../../mzs/components/StateViews";
import { t } from "../../mzs/i18n";
import { DataManagerPage } from "../DataManager/DataManager";
import { ProjectSettingsPage } from "../../mzs/pages/Projects/ProjectSettingsPage";
import "./Projects.prefix.css";

export const ProjectsPage = () => {
  return <ProjectsListPage />;
};

const CreateProjectRoute = () => {
  const { has, isLoading } = usePermissions();
  if (isLoading) return <LoadingState />;
  return has("projects.create") ? <CreateProjectPage /> : <NoPermissionState />;
};

ProjectsPage.title = () => t("projects.title");
ProjectsPage.path = "/projects";
ProjectsPage.exact = true;
ProjectsPage.routes = ({ store }) => [
  {
    title: () => t("create.title"),
    path: "/create",
    exact: true,
    component: CreateProjectRoute,
  },
  {
    title: () => store.project?.title,
    path: "/:id(\\d+)",
    exact: true,
    component: () => {
      const params = useRouterParams();

      return <Redirect to={`/projects/${params.id}/data`} />;
    },
    pages: {
      DataManagerPage,
      ProjectSettingsPage,
      LegacySettingsRedirect: {
        path: "/settings/:section+",
        exact: true,
        component: () => {
          const { id } = useRouterParams();
          return <Redirect to={`/projects/${id}/settings`} />;
        },
      },
    },
  },
];
