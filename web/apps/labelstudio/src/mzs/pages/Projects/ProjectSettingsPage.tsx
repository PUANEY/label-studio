/**
 * 项目设置独立路由页（/projects/:id/settings）。
 *
 * 复用 ProjectSettingsModal 的五个标签页与保存/未保存/危险清理逻辑，
 * 不使用 Label Studio 原生 Settings 页面，避免英文原生页与推广元素。
 */

import { useUpdatePageTitle } from "@humansignal/core";
import { useHistory, useParams } from "react-router-dom";
import { Button, Typography } from "@humansignal/ui";
import { ArrowLeftIcon } from "@phosphor-icons/react";
import { t as translate, useI18n } from "../../i18n";
import { usePermissions } from "../../api/hooks";
import { LoadingState, NoPermissionState } from "../../components/StateViews";
import {
  ProjectSettingsContent,
  ProjectSettingsUnsavedDialog,
  useProjectSettingsController,
} from "./ProjectSettingsModal";

export const ProjectSettingsPage = () => {
  const { has, isLoading: accessLoading } = usePermissions();
  if (accessLoading) return <LoadingState rows={6} />;
  if (!has("projects.change")) return <NoPermissionState />;
  return <ProjectSettingsPageBody />;
};

const ProjectSettingsPageBody = () => {
  const { id } = useParams<{ id?: string }>();
  const history = useHistory();
  const { t } = useI18n();
  const projectId = Number(id);
  const backToProjects = () => history.push("/projects");
  const controller = useProjectSettingsController({
    projectId: Number.isFinite(projectId) ? projectId : 0,
    onClose: backToProjects,
  });
  const { detail, tab, save, saving, policySaving, requestClose } = controller;
  const title = detail ? t("settings.title", { name: detail.project.title }) : t("projects.settings");
  useUpdatePageTitle(title);

  return (
    <div
      className="mzs-project-settings-page mx-auto flex w-full max-w-[920px] flex-col gap-wide p-wide"
      data-testid="mzs-project-settings"
    >
      <div className="flex flex-wrap items-center justify-between gap-tight">
        <div className="flex min-w-0 items-center gap-tight">
          <Button
            look="ghost"
            variant="neutral"
            size="small"
            aria-label={t("common.back")}
            onClick={requestClose}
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
