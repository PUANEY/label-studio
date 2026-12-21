import { useHistory } from "react-router-dom";
import { useUpdatePageTitle } from "@humansignal/core";
import { OverviewPage } from "../../mzs/pages/Home/OverviewPage";
import { t } from "../../mzs/i18n";
import type { Page } from "../types/Page";

export const HomePage: Page = () => {
  const history = useHistory();

  useUpdatePageTitle(t("home.title"));

  // 新建走两步式页面（项目 / 新建项目），不再使用原生弹窗。
  return <OverviewPage onCreateProject={() => history.push("/projects/create")} />;
};

HomePage.title = () => t("home.title");
HomePage.path = "/";
HomePage.exact = true;
