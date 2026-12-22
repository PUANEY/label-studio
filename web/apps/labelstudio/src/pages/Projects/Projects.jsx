import { Redirect } from "react-router-dom";
import { useParams as useRouterParams } from "react-router";
import { ProjectsListPage } from "../../mzs/pages/Projects/ProjectsListPage";
import { CreateProjectPage } from "../../mzs/pages/Projects/CreateProjectPage";
import { t } from "../../mzs/i18n";
import { DataManagerPage } from "../DataManager/DataManager";
import { ProjectSettingsPage } from "../../mzs/pages/Projects/ProjectSettingsPage";
import "./Projects.prefix.css";

export const ProjectsPage = () => {
  return <ProjectsListPage />;
};

ProjectsPage.title = () => t("projects.title");
ProjectsPage.path = "/projects";
ProjectsPage.exact = true;
ProjectsPage.routes = ({ store }) => [
  {
    title: () => t("create.title"),
    path: "/create",
    exact: true,
    component: CreateProjectPage,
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
    },
  },
];
