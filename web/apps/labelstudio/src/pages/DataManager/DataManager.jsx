import { Button, buttonVariant, ModalWindow, ToastContext, ToastType, Spinner } from "@humansignal/ui";
import { useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { createTitleFromSegments, useUpdatePageTitle } from "@humansignal/core";
import { generatePath, useHistory } from "react-router";
import { Link, NavLink } from "react-router-dom";
import { Space } from "../../components/Space/Space";
import { useAPI } from "../../providers/ApiProvider";
import { useProject } from "../../providers/ProjectProvider";
import { useContextProps, useParams } from "../../providers/RoutesProvider";
import { addCrumb, deleteCrumb } from "../../services/breadrumbs";
import { cn } from "../../utils/bem";
import { isDefined } from "../../utils/helpers";
import { ImportModal } from "../CreateProject/Import/ImportModal";
import { ExportPage } from "../ExportPage/ExportPage";
import { clearProjectHotkeysRuntime } from "@humansignal/app-common/pages/AccountSettings/hooks/useHotkeys";
import { initializeDataManager } from "./initializeDataManager";
import { MzsDmBar } from "../../mzs/pages/DataManager/MzsDmBar";
import { ProjectSettingsModal } from "../../mzs/pages/Projects/ProjectSettingsModal";
import { usePermissions } from "../../mzs/api/hooks";
import { useI18n } from "../../mzs/i18n";
import { useReloadDataManagerOnProjectChange } from "./useReloadDataManagerOnProjectChange";
import { sanitizeHtml } from "../../../../../libs/editor/src/utils/sanitizeHtml";

import "./DataManager.prefix.css";

const loadDependencies = () => [import("@humansignal/datamanager"), import("@humansignal/editor")];

export { initializeDataManager };

const buildLink = (path, params) => {
  return generatePath(`/projects/:id${path}`, params);
};

export const DataManagerPage = ({ ...props }) => {
  const { t } = useI18n();
  const dependencies = useMemo(loadDependencies, []);
  const toast = useContext(ToastContext);
  const root = useRef();
  const params = useParams();
  const history = useHistory();
  const api = useAPI();
  const { project, fetchProject } = useProject();
  const { has, isLoading: accessLoading, isError: accessError } = usePermissions();
  const canChangeSettings = !accessError && has("projects.change");
  const canManageStorage = !accessError && has("storages.manage");
  const settingsAccess = useRef({ canChangeSettings, canManageStorage });
  settingsAccess.current = { canChangeSettings, canManageStorage };
  const setContextProps = useContextProps();
  const [crashed, _setCrashed] = useState(false);
  const [dmInstance, setDmInstance] = useState(null);
  const [dmMode, setDmMode] = useState("explorer");
  useUpdatePageTitle(
    createTitleFromSegments([project?.title, t(dmMode === "explorer" ? "dm.dataTitle" : "dm.labeling")]),
  );
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [loading, setLoading] = useState(!window.DataManager || !window.LabelStudio);
  const dataManagerRef = useRef();
  /** Bumped in destroyDM so in-flight init after unmount cannot construct a detached DM. */
  const initGenerationRef = useRef(0);
  const projectId = project?.id;

  const init = useCallback(async () => {
    if (!window.LabelStudio || accessLoading) return;
    if (!window.DataManager) return;
    if (!root.current) return;
    if (!project?.id) return;
    if (dataManagerRef.current) return;

    const generation = initGenerationRef.current;

    const mlBackends = await api.callApi("mlBackends", {
      params: { project: project.id },
    });

    if (generation !== initGenerationRef.current || dataManagerRef.current || !root.current) {
      return;
    }

    const interactiveBacked = (mlBackends ?? []).find(({ is_interactive }) => is_interactive);

    const created = await initializeDataManager(
      root.current,
      {
        ...props,
        tabControls: canChangeSettings
          ? props?.tabControls
          : { add: false, delete: false, edit: false, duplicate: false, lock: false, persist: false },
        // 行内操作列的按钮级授权（审计 P1-4）：只进入标注 / 可删除。
        interfaces: {
          ...(props?.interfaces ?? {}),
          mzsRowActions: true,
          mzsFocus: true,
          mzsRowLabel: has("annotations.create"),
          mzsRowDelete: has("tasks.delete"),
          projectSettings: settingsAccess.current.canChangeSettings,
          connectSourceStorage: settingsAccess.current.canManageStorage,
        },
      },
      {
        ...params,
        project,
        autoAnnotation: isDefined(interactiveBacked),
      },
      { isCancelled: () => generation !== initGenerationRef.current },
    );

    if (!created || generation !== initGenerationRef.current) {
      created?.destroy();
      return;
    }

    dataManagerRef.current = created;
    const dataManager = created;
    setDmInstance(created);
    dataManager.on("modeChanged", setDmMode);

    Object.assign(window, { dataManager });

    dataManager.on("crash", (details) => {
      const error = details?.error;
      const isMissingTaskError = error?.startsWith("Task ID:");
      const isMissingProjectError = error?.startsWith("Project ID:");

      if (isMissingTaskError || isMissingProjectError) {
        const message = `The ${
          isMissingTaskError ? "task" : "project"
        } you are trying to access does not exist or is no longer available.`;

        toast.show({
          message,
          type: ToastType.error,
          duration: 10000,
        });
      }

      if (isMissingTaskError) {
        history.push(buildLink("", { id: params?.id ?? project?.id }));
      } else if (isMissingProjectError) {
        history.push("/projects");
      }
    });

    // 设置入口复用统一弹窗（审计 P1-4）；旧深链 /projects/:id/settings 仍可直接访问。
    dataManager.on("settingsClicked", () => {
      if (settingsAccess.current.canChangeSettings) setSettingsOpen(true);
    });

    dataManager.on("importClicked", () => {
      history.push(buildLink("/data/import", { id: params?.id ?? project?.id }));
    });

    // Navigate to Storage Settings and auto-open Add Source Storage modal
    dataManager.on("openSourceStorageModal", () => {
      if (settingsAccess.current.canManageStorage) {
        history.push({
          pathname: buildLink("/settings/storage", { id: params?.id ?? project?.id }),
          search: "?open=source",
        });
      }
    });

    dataManager.on("exportClicked", () => {
      history.push(buildLink("/data/export", { id: params?.id ?? project?.id }));
    });

    dataManager.on("error", (response) => {
      api.handleError(response);
    });

    dataManager.on("toast", ({ message, type, id, duration }) => {
      toast.show({ message, type, id, duration });
    });

    dataManager.on("toast:dismiss", ({ id } = {}) => {
      toast.dismiss(id);
    });

    dataManager.on("navigate", (route) => {
      const target = route.replace(/^projects/, "");

      if (target) history.push(buildLink(target, { id: params?.id ?? project?.id }));
      else history.push("/projects");
    });

    if (interactiveBacked) {
      dataManager.on("lsf:regionFinishedDrawing", (_reg, group) => {
        const { lsf, task, currentAnnotation: annotation } = dataManager.lsf;
        const ids = group.map((r) => r.cleanId);
        const result = annotation.serializeAnnotation().filter((res) => ids.includes(res.id));

        const suggestionsRequest = api.callApi("mlInteractive", {
          params: { pk: interactiveBacked.id },
          body: {
            task: task.id,
            context: { result },
          },
        });

        // we'll check that we are processing the same task
        const wrappedRequest = suggestionsRequest.then((response) => {
          if (annotation !== dataManager.lsf?.currentAnnotation) throw new Error("Annotation changed");
          return response;
        });

        lsf.loadSuggestions(wrappedRequest, (response) => {
          if (response.data) {
            return response.data.result;
          }

          return null;
        });
      });
    }

    setContextProps({ dmRef: dataManager });
  }, [projectId, accessLoading]);

  const destroyDM = useCallback(() => {
    initGenerationRef.current += 1;
    if (dataManagerRef.current) {
      dataManagerRef.current.destroy();
      dataManagerRef.current = null;
    }
    setDmInstance(null);
    setDmMode("explorer");
    // Allow re-init if the same root node is reused across projects.
    if (root.current?.dataset?.dmInitialized) {
      delete root.current.dataset.dmInitialized;
    }
    // Project overrides must not stick on Home / Projects / Help after leaving DM.
    clearProjectHotkeysRuntime();
  }, []);

  // Must run before the init effect so a same-mount :id change clears the old DM first.
  useReloadDataManagerOnProjectChange(projectId, destroyDM);

  useEffect(() => {
    Promise.all(dependencies)
      .then(() => setLoading(false))
      .then(init);
  }, [init]);

  useEffect(() => {
    // destroy the data manager when the component is unmounted
    return () => destroyDM();
  }, [destroyDM]);

  return crashed ? (
    <div className={cn("crash").toClassName()}>
      <div className={cn("crash").elem("info").toClassName()}>{t("dm.projectDeleted")}</div>

      <Button to="/projects" aria-label={t("dm.backToProjects")}>
        {t("dm.backToProjects")}
      </Button>
    </div>
  ) : (
    <>
      {loading && (
        <div className="flex-1 absolute inset-0">
          <Spinner size="large" fill />
        </div>
      )}
      <div
        className={`mzs-dm-wrapper${dmInstance && dmMode === "explorer" ? " mzs-dm-wrapper_with-bar" : ""}`}
        data-mzs-workbench={dmInstance && dmMode !== "explorer" ? dmMode : undefined}
      >
        {dmInstance && <MzsDmBar dm={dmInstance} projectId={projectId} projectTitle={project?.title ?? ""} />}
        {/* Allow this to exist before the DataManager is initialized as the async app.fetchData call eventually calls startLabeling, and that requires the root element to exist */}
        <div ref={root} className={cn("datamanager").toClassName()} />
      </div>

      {canChangeSettings && settingsOpen && projectId !== undefined && (
        <ProjectSettingsModal
          projectId={projectId}
          onProjectSaved={() => fetchProject(projectId, true)}
          onClose={() => setSettingsOpen(false)}
        />
      )}
    </>
  );
};

DataManagerPage.path = "/data";
DataManagerPage.pages = {
  ExportPage,
  ImportModal,
};
DataManagerPage.context = ({ dmRef }) => {
  const { t } = useI18n();
  const { project } = useProject();
  const { has, isError } = usePermissions();
  const [mode, setMode] = useState(dmRef?.mode ?? "explorer");
  const [instructionsTitle, setInstructionsTitle] = useState(null);

  const links = {
    "/settings": t("dm.settings"),
  };

  const updateCrumbs = (currentMode) => {
    const isExplorer = currentMode === "explorer";

    if (isExplorer) {
      deleteCrumb("dm-crumb");
    } else {
      addCrumb({
        key: "dm-crumb",
        title: t("dm.labeling"),
      });
    }
  };

  const showLabelingInstruction = (currentMode) => {
    const isLabelStream = currentMode === "labelstream";
    const { expert_instruction, show_instruction } = project;

    if (isLabelStream && show_instruction && expert_instruction) {
      setInstructionsTitle(t("dm.labelingInstructions"));
    }
  };

  const onDMModeChanged = (currentMode) => {
    setMode(currentMode);
    updateCrumbs(currentMode);
    showLabelingInstruction(currentMode);
  };

  useEffect(() => {
    if (dmRef) {
      dmRef.on("modeChanged", onDMModeChanged);
    }

    return () => {
      dmRef?.off?.("modeChanged", onDMModeChanged);
    };
  }, [dmRef, project]);

  return project && project.id ? (
    <Space size="small">
      {project.expert_instruction && mode !== "explorer" && (
        <Button size="small" look="outlined" onClick={() => setInstructionsTitle(t("dm.instructions"))}>
          {t("dm.instructions")}
        </Button>
      )}

      {!isError &&
        has("projects.change") &&
        Object.entries(links).map(([path, label]) => (
          <Link
            key={path}
            tag={NavLink}
            className={buttonVariant({ size: "small", look: "outlined" })}
            to={`/projects/${project.id}${path}`}
            data-external
          >
            {label}
          </Link>
        ))}
      <ModalWindow
        open={instructionsTitle !== null}
        onOpenChange={(open) => !open && setInstructionsTitle(null)}
        title={instructionsTitle ?? t("dm.instructions")}
        size="medium"
        closeOnFocusOutside={false}
        dataTestId="labeling-instructions-modal"
      >
        <div dangerouslySetInnerHTML={{ __html: sanitizeHtml(project.expert_instruction ?? "") }} />
      </ModalWindow>
    </Space>
  ) : null;
};
