import { useUpdatePageTitle } from "@humansignal/core";
import { useHistory, useParams } from "react-router-dom";
import { t as translate, useI18n } from "../../i18n";
import { useAccess } from "../../api/hooks";
import { ErrorState, LoadingState, NoPermissionState } from "../../components/StateViews";
import { ProjectSettingsModal } from "./ProjectSettingsModal";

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

// The exact legacy URL is still a valid entry point to the shared modal.
export const ProjectSettingsPage = () => {
  const { id } = useParams<{ id: string }>();
  const history = useHistory();
  const { t } = useI18n();
  useUpdatePageTitle(t("projects.settings"));

  const close = () => {
    const navigation = (window as Window & { navigation?: { canGoBack: boolean } }).navigation;
    // Unlike history.length, these APIs distinguish back entries from forward-only entries.
    const canGoBack =
      "canGo" in history && typeof history.canGo === "function"
        ? history.canGo(-1)
        : (navigation?.canGoBack ?? Boolean(history.location.key));
    if (canGoBack) history.goBack();
    else history.replace("/projects");
  };

  return (
    <ProjectSettingsAccess>
      <ProjectSettingsModal projectId={Number(id)} onClose={close} />
    </ProjectSettingsAccess>
  );
};

ProjectSettingsPage.path = "/settings";
ProjectSettingsPage.exact = true;
ProjectSettingsPage.title = () => translate("projects.settings");
