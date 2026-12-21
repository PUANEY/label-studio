import { ProjectsPage } from "./Projects/Projects";
import { HomePage } from "./Home/HomePage";
import { OrganizationPage } from "./Organization";
import { ModelsPage } from "./Organization/Models/ModelsPage";
import { pages } from "@humansignal/app-common";
import { SystemPage } from "../mzs/pages/System";
import { DeliveryCenterRoute } from "../mzs/pages/Deliveries";

export const Pages = [
  HomePage,
  ProjectsPage,
  OrganizationPage,
  ModelsPage,
  DeliveryCenterRoute,
  SystemPage,
  pages.AccountSettingsPage,
].filter(Boolean);
