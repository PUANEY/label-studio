/**
 * 项目设置独立路由页（/projects/:id/settings）。
 *
 * 复用 ProjectSettingsModal 的五个标签页与保存/未保存/危险清理逻辑，
 * 不使用 Label Studio 原生 Settings 页面，避免英文原生页与推广元素。
 */

import { useCallback } from "react";
import { useUpdatePageTitle } from "@humansignal/core";
import { useHistory, useParams } from "react-router-dom";
import { Button, Typography } from "@humansignal/ui";
import { ArrowLeftIcon } from "@phosphor-icons/react";
import { t as translate, useI18n } from "../../i18n";
import { LeaveBlocker, type LeaveBlockerCallbacks } from "../../../components/LeaveBlocker/LeaveBlocker";
import { useAccess } from "../../api/hooks";
import { ErrorState, LoadingState, NoPermissionState } from "../../components/StateViews";
import {
  ProjectSettingsContent,
  ProjectSettingsUnsavedDialog,
  useProjectSettingsController,
} from "./ProjectSettingsModal";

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
  const { detail, tab, save, saving, policySaving, dirty, requestNavigation } = controller;
  const onBlock = useCallback((callbacks: LeaveBlockerCallbacks) => requestNavigation(callbacks), [requestNavigation]);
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
    <div
      className="mzs-project-settings-page mx-auto flex w-full max-w-[920px] flex-col gap-wide p-wide"
      data-testid="mzs-project-settings"
    >
      <LeaveBlocker active={dirty} onBlock={onBlock} />
      <div className="flex flex-wrap items-center justify-between gap-tight">
        <div className="flex min-w-0 items-center gap-tight">
          <Button
            look="ghost"
            variant="neutral"
            size="small"
            aria-label={t("common.back")}
            onClick={goBack}
            leading={<ArrowLeftIcon />}
            data-testid="mzs-settings-back"
          />
          <Typography variant="headline" size="small" className="truncate text-xl font-semibold">
            {title}
          </Typography>
        </div>
        {tab !== "danger" && detail && (
          <Button
            onClick={save}
            waiting={tab === "prelabel" ? policySaving : saving}
            data-testid={`mzs-settings-${tab}-save`}
          >
            {t("common.save")}
          </Button>
        )}
      </div>

      <div className="mzs-content-card overflow-hidden">
        <ProjectSettingsContent controller={controller} />
      </div>

      <ProjectSettingsUnsavedDialog controller={controller} />
    </div>
  );
};

ProjectSettingsPage.path = "/settings";
ProjectSettingsPage.exact = true;
ProjectSettingsPage.title = () => translate("projects.settings");
