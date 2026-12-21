import { useAtom } from "jotai";
import { useUpdatePageTitle } from "@humansignal/core";
import { OverviewPage } from "../../mzs/pages/Home/OverviewPage";
import { t } from "../../mzs/i18n";
import { CreateProject } from "../CreateProject/CreateProject";
import type { Page } from "../types/Page";
import { creationDialogOpen } from "./atoms";

export const HomePage: Page = () => {
  const [modalIsOpen, setModalIsOpen] = useAtom(creationDialogOpen);

  useUpdatePageTitle(t("home.title"));

  return (
    <>
      <OverviewPage onCreateProject={() => setModalIsOpen(true)} />
      {modalIsOpen && <CreateProject onClose={() => setModalIsOpen(false)} />}
    </>
  );
};

HomePage.title = () => t("home.title");
HomePage.path = "/";
HomePage.exact = true;
