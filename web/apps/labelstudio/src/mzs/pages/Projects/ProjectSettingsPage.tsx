/**
 * 项目设置独立路由页（/projects/:id/settings）。
 *
 * 复用 ProjectSettingsModal 的五个标签页与保存/未保存/危险清理逻辑，
 * 不使用 Label Studio 原生 Settings 页面，避免英文原生页与推广元素。
 */

import { useUpdatePageTitle } from "@humansignal/core";
import { useHistory, useParams } from "react-router-dom";
import { Button, Card } from "../../ui/antd";
import { PageHeader } from "../../ui";
import layout from "../../ui/layout.module.css";
import { t as translate, useI18n } from "../../i18n";
import { useAccess } from "../../api/hooks";
import { ErrorState, LoadingState, NoPermissionState } from "../../components/StateViews";
import { ProjectSettingsContent, ProjectSettingsUnsavedDialog } from "./ProjectSettingsModal";
import { useProjectSettingsController } from "./useProjectSettingsController";

export const ProjectSettingsAccess = ({
  children,
  permission = "projects.change",
}: {
  children: React.ReactNode;
  permission?: string;
}) => {
  const access = useAccess();
  if (access.isLoading) return <LoadingState rows={6} />;
  if (access.isError) return <ErrorState error={access.error} onRetry={access.refetch} />;
  if (!access.data?.permissions.includes(permission)) return <NoPermissionState />;
  return <>{children}</>;
};

export const ProjectSettingsPage = () => {
  const { id } = useParams<{ id: string }>();
  return (
    <ProjectSettingsAccess>
      <ProjectSettingsPageBody key={id} projectId={Number(id)} />
    </ProjectSettingsAccess>
  );
};

const ProjectSettingsPageBody = ({ projectId }: { projectId: number }) => {
  const history = useHistory();
  const { t } = useI18n();
  const controller = useProjectSettingsController({ projectId });
  const { detail, tab, save, saving } = controller;
  const title = detail ? t("settings.title", { name: detail.project.title }) : t("projects.settings");
  useUpdatePageTitle(title);

  const goBack = () => {
    const navigation = (window as Window & { navigation?: { canGoBack: boolean } }).navigation;
    // Unlike history.length, these APIs distinguish back entries from forward-only entries.
    const canGoBack =
      "canGo" in history && typeof history.canGo === "function"
        ? history.canGo(-1)
        : (navigation?.canGoBack ?? history.length > 1);
    if (canGoBack) history.goBack();
    else history.replace("/projects");
  };

  return (
    <div className={`${layout.pageStack} mx-auto w-full max-w-[968px]`} data-testid="mzs-project-settings">
      <PageHeader
        title={title}
        actions={
          <>
            <Button onClick={goBack} disabled={saving} data-testid="mzs-settings-back">
              {t("common.back")}
            </Button>
            {tab !== "danger" && detail && (
              <Button
                type="primary"
                onClick={() => void save()}
                loading={saving}
                data-testid={`mzs-settings-${tab}-save`}
              >
                {t("common.save")}
              </Button>
            )}
          </>
        }
      />
      <Card>
        <ProjectSettingsContent controller={controller} />
      </Card>

      <ProjectSettingsUnsavedDialog controller={controller} />
    </div>
  );
};

ProjectSettingsPage.path = "/settings";
ProjectSettingsPage.exact = true;
ProjectSettingsPage.title = () => translate("projects.settings");
