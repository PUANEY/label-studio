import { useUpdatePageTitle } from "@humansignal/core";
import { useHistory, useParams } from "react-router-dom";
import { t as translate, useI18n } from "../../i18n";
import { useAccess } from "../../api/hooks";
import { ErrorState, LoadingState, NoPermissionState } from "../../components/StateViews";
import { Button } from "../../ui/antd";
import layout from "../../ui/layout.module.css";
import { PageHeader } from "../../ui";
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
  const history = useHistory();
  const { t } = useI18n();
  const close = () => {
    const navigation = (window as Window & { navigation?: { canGoBack: boolean } }).navigation;
    const canGoBack =
      "canGo" in history && typeof history.canGo === "function"
        ? history.canGo(-1)
        : (navigation?.canGoBack ?? Boolean(history.location.key));
    if (canGoBack) history.goBack();
    else history.replace("/projects");
  };
  const controller = useProjectSettingsController({
    projectId: Number(id),
    onClose: close,
  });
  const { detail, tab, save, saving, pending, requestClose } = controller;
  useUpdatePageTitle(detail ? t("settings.title", { name: detail.project.title }) : t("projects.settings"));
  const canClose = !saving && !pending;

  return (
    <ProjectSettingsAccess>
      <div className={`${layout.pageStack} mx-auto w-full max-w-[1024px]`} data-testid="mzs-project-settings-page">
        <PageHeader
          title={detail ? t("settings.title", { name: detail.project.title }) : t("projects.settings")}
          actions={
            <>
              {detail && tab !== "danger" && (
                <Button
                  type="primary"
                  onClick={() => void save()}
                  loading={saving}
                  disabled={!!pending}
                  data-testid={`mzs-settings-${tab}-save`}
                >
                  {t("common.save")}
                </Button>
              )}
              <Button onClick={requestClose} disabled={!canClose} data-testid="mzs-settings-close">
                {t("common.back")}
              </Button>
            </>
          }
        />
        <div data-testid="mzs-project-settings">
          <ProjectSettingsContent controller={controller} />
        </div>
      </div>
      <ProjectSettingsUnsavedDialog controller={controller} />
    </ProjectSettingsAccess>
  );
};

ProjectSettingsPage.path = "/settings";
ProjectSettingsPage.exact = true;
ProjectSettingsPage.title = () => translate("projects.settings");
