import { DataManagerShellSkeleton } from "@humansignal/app-common";
import { Button, ModalWindow, ToastContext, ToastType } from "@humansignal/ui";
import { Button as AntButton, Layout, Drawer, Popover, Modal as AntModal, Tooltip as AntTooltip } from "antd5";
import { ArrowLeftIcon, CaretLeftIcon, CaretRightIcon, ListBulletsIcon, KeyboardIcon } from "@phosphor-icons/react";
import keymaster from "keymaster";
import { observer } from "mobx-react-lite";
import { useCallback, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { createTitleFromSegments, useUpdatePageTitle } from "@humansignal/core";
import { useI18n as useSdkI18n } from "@humansignal/core/lib/i18n";
import { generatePath, Redirect, useHistory } from "react-router";
import { Space } from "../../components/Space/Space";
import { useAPI } from "../../providers/ApiProvider";
import { useProject } from "../../providers/ProjectProvider";
import { useContextProps, useFixedLocation, useParams } from "../../providers/RoutesProvider";
import { addCrumb, deleteCrumb } from "../../services/breadrumbs";
import { cn } from "../../utils/bem";
import { isDefined } from "../../utils/helpers";
import { ImportModal } from "../CreateProject/Import/ImportModal";
import { ExportPage } from "../ExportPage/ExportPage";
import { clearProjectHotkeysRuntime } from "@humansignal/app-common/pages/AccountSettings/hooks/useHotkeys";
import { discoverInteractiveBackend, initializeDataManager } from "./initializeDataManager";
import { MzsDmBar } from "../../mzs/pages/DataManager/MzsDmBar";
import { DmDeliveryAction } from "../../mzs/pages/Deliveries/DmDeliveryAction";
import { getThemePreference, resolveTheme, subscribeTheme } from "../../mzs/theme";
import { MzsAntProvider } from "../../mzs/ui/theme";
import { ProjectSettingsModal } from "../../mzs/pages/Projects/ProjectSettingsModal";
import { usePermissions } from "../../mzs/api/hooks";
import { useI18n } from "../../mzs/i18n";
import { useReloadDataManagerOnProjectChange } from "./useReloadDataManagerOnProjectChange";
import { sanitizeHtml } from "../../../../../libs/editor/src/utils/sanitizeHtml";

import "./DataManager.prefix.css";

const loadDependencies = () => [import("@humansignal/datamanager"), import("@humansignal/editor")];

const DmSdkProvider = ({ children }) => {
  const { locale } = useI18n();
  const themeMode = useSyncExternalStore(
    subscribeTheme,
    () => resolveTheme(getThemePreference()),
    () => "light",
  );
  return (
    <MzsAntProvider themeMode={themeMode} locale={locale}>
      {children}
    </MzsAntProvider>
  );
};

export const DmFocusBar = observer(({ store }) => {
  const { t, isZh } = useSdkI18n();
  const { focus } = store.SDK;
  const current = store.taskStore.selected?.id;
  const [listOpen, setListOpen] = useState(false);
  const stream = store.SDK.isLabelStream;
  const editor = store.SDK.lsf?.lsf;
  const rows = stream ? (editor?.taskHistory ?? []) : focus.rows;
  const idOf = (row) => (stream ? row.taskId : (row.task_id ?? row.id));
  const position = rows.findIndex((row) => idOf(row) === current);
  const listLabel = stream ? (isZh ? "标注历史" : "Task history") : isZh ? "任务列表" : "Task list";
  const promptOpen = !!focus.prompt;
  const shortcutsEnabled = editor?.settings?.enableHotkeys !== false;
  const listDisabled = position < 0 || (stream && window.APP_SETTINGS?.label_stream_navigation_disabled);
  const previous = focus.neighbor(-1);
  const next = focus.neighbor(1);
  useEffect(() => {
    if (listOpen || promptOpen || !shortcutsEnabled) return;
    const navigate = (event) => {
      if (!event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || event.repeat || event.defaultPrevented)
        return;
      if (
        event.target.closest?.('input, textarea, select, [contenteditable=true], [role="textbox"]') ||
        Array.from(document.querySelectorAll('[role="dialog"][aria-modal="true"]')).some(
          (dialog) => dialog.getClientRects().length > 0 && getComputedStyle(dialog).visibility !== "hidden",
        )
      )
        return;
      const step = event.code === "BracketLeft" ? -1 : event.code === "BracketRight" ? 1 : 0;
      if (!step || !focus.neighbor(step)) return;
      event.preventDefault();
      focus.move(step);
    };
    document.addEventListener("keydown", navigate);
    return () => document.removeEventListener("keydown", navigate);
  }, [focus, listOpen, promptOpen, shortcutsEnabled]);
  useEffect(() => {
    if (!promptOpen && !listOpen) return;
    const previousScope = keymaster.getScope();
    keymaster.setScope("__none__");
    return () => {
      if (keymaster.getScope() === "__none__") keymaster.setScope(previousScope);
    };
  }, [promptOpen, listOpen]);
  return (
    <nav className="mzs-workbench-nav" aria-label={t("dm.labeling")} data-testid="mzs-focus">
      <AntButton type="text" icon={<ArrowLeftIcon />} onClick={() => focus.leave()}>
        {t("dm.focus.back")}
      </AntButton>
      <span className="mzs-workbench-nav__task" aria-live="polite" aria-busy={focus.busy}>
        {current != null && <strong>{t("dm.focus.task", { id: current })}</strong>}
        {position >= 0 && !listDisabled && (
          <span>
            {position + 1} / {rows.length}
          </span>
        )}
      </span>
      <div className="mzs-workbench-nav__steps">
        <AntButton icon={<CaretLeftIcon />} disabled={!previous} onClick={() => focus.move(-1)}>
          {t("dm.focus.previous")}
        </AntButton>
        <AntButton icon={<CaretRightIcon />} iconPosition="end" disabled={!next} onClick={() => focus.move(1)}>
          {t("dm.focus.next")}
        </AntButton>
      </div>
      <div className="mzs-workbench-nav__tools">
        {shortcutsEnabled && (
          <Popover
            trigger={["click", "hover"]}
            title={isZh ? "切换任务" : "Switch tasks"}
            content={
              <div className="mzs-task-keys">
                <span>{t("dm.focus.previous")}</span>
                <kbd>Alt + [</kbd>
                <span>{t("dm.focus.next")}</span>
                <kbd>Alt + ]</kbd>
              </div>
            }
          >
            <AntButton type="text" aria-label={isZh ? "快捷键" : "Shortcuts"} icon={<KeyboardIcon size={19} />} />
          </Popover>
        )}
        <AntButton
          icon={<ListBulletsIcon size={17} />}
          disabled={listDisabled || focus.busy}
          onClick={() => setListOpen(true)}
          data-testid="mzs-focus-list"
        >
          {listLabel}
        </AntButton>
      </div>
      <Drawer destroyOnHidden title={listLabel} width={320} open={listOpen} onClose={() => setListOpen(false)}>
        <div className="mzs-focus-list">
          <span>
            {stream
              ? isZh
                ? "当前队列已访问的任务"
                : "Visited in this queue"
              : isZh
                ? "当前视图已加载的任务"
                : "Loaded in this view"}
          </span>
          {listOpen &&
            rows.map((row, index) => (
              <AntButton
                key={row.id ?? row.taskId}
                aria-current={index === position ? "step" : undefined}
                disabled={listDisabled || focus.busy}
                data-testid={`mzs-focus-task-${idOf(row)}`}
                onClick={() => {
                  setListOpen(false);
                  if (index !== position) focus.move(index - position);
                }}
              >
                <span>{t("dm.focus.task", { id: idOf(row) })}</span>
                {index === position ? (
                  <strong>{isZh ? "当前" : "Current"}</strong>
                ) : (
                  !stream &&
                  row.completed_at !== undefined && (
                    <span>{row.completed_at ? (isZh ? "已标注" : "Labeled") : isZh ? "未标注" : "Unlabeled"}</span>
                  )
                )}
              </AntButton>
            ))}
        </div>
      </Drawer>
      <AntModal
        open={promptOpen}
        maskClosable={false}
        onCancel={() => focus.choose("keep")}
        title={t("dm.focus.unsaved")}
        centered
        footer={[
          <AntButton key="keep" onClick={() => focus.choose("keep")}>
            {isZh ? "继续编辑" : "Keep editing"}
          </AntButton>,
          <AntButton key="discard" danger onClick={() => focus.choose("discard")}>
            {isZh ? "放弃修改" : "Discard changes"}
          </AntButton>,
          <AntButton key="save" type="primary" onClick={() => focus.choose("save")}>
            {isZh ? "保存并继续" : "Save and continue"}
          </AntButton>,
        ]}
      >
        <div data-testid="mzs-focus-prompt">{t("dm.focus.saveHint")}</div>
      </AntModal>
    </nav>
  );
});

const DmRowActionButton = ({ action, busy, children, ...props }) => (
  <AntButton
    {...props}
    size="small"
    type={action === "confirm" ? "primary" : action === "cancel" ? "default" : "link"}
    danger={action === "delete" || action === "confirm"}
    loading={busy}
  >
    {children}
  </AntButton>
);

// The SDK has its own ReactDOM root. Keep these component identities stable across theme and locale changes.
const dmAppUI = {
  Provider: DmSdkProvider,
  FocusBar: DmFocusBar,
  RowActionButton: DmRowActionButton,
  RowActionTooltip: AntTooltip,
};

export { initializeDataManager };

const buildLink = (path, params) => {
  return generatePath(`/projects/:id${path}`, params);
};

const canImportData = (has) => has("tasks.create") && has("tasks.change");
const canExportData = (has) => has("deliveries.view") && has("deliveries.create") && has("deliveries.download");

const protectDataModal = (Modal, canOpen) => {
  const ProtectedModal = () => {
    const { has, isLoading, isError } = usePermissions();
    const { pathname, search } = useFixedLocation();
    if (isLoading) return null;
    if (isError || !canOpen(has)) {
      return <Redirect to={{ pathname: pathname.replace(/\/(import|export)\/?$/, ""), search }} />;
    }
    return <Modal />;
  };
  ProtectedModal.path = Modal.path;
  ProtectedModal.modal = true;
  return ProtectedModal;
};

const DataImportModal = protectDataModal(ImportModal, canImportData);
const DataExportModal = protectDataModal(ExportPage, canExportData);

export const DataManagerPage = ({ ...props }) => {
  const { t } = useI18n();
  const dependencies = useMemo(loadDependencies, []);
  const toast = useContext(ToastContext);
  const root = useRef();
  const params = useParams();
  const history = useHistory();
  const api = useAPI();
  const { project, fetchProject } = useProject();
  const { has, hasAll, isLoading: accessLoading, isError: accessError } = usePermissions();
  const canChangeSettings = !accessError && has("projects.change");
  // Discovery needs models.view, and the capabilities probe itself calls interactive-annotating.
  const canUseInteractiveML =
    !accessError && hasAll(["models.view", "tasks.view", "prelabel.run", "predictions.manage"]);
  const settingsAccess = useRef({ canChangeSettings });
  settingsAccess.current = { canChangeSettings };
  const setContextProps = useContextProps();
  const [crashed, _setCrashed] = useState(false);
  const [dmInstance, setDmInstance] = useState(null);
  const [dmMode, setDmMode] = useState("explorer");
  const [deliverySelection, setDeliverySelection] = useState(null);
  useUpdatePageTitle(
    createTitleFromSegments([project?.title, t(dmMode === "explorer" ? "dm.dataTitle" : "dm.labeling")]),
  );
  const [settingsProjectId, setSettingsProjectId] = useState(null);
  const [loading, setLoading] = useState(!window.DataManager || !window.LabelStudio);
  const dataManagerRef = useRef();
  /** Bumped in destroyDM so in-flight init after unmount cannot construct a detached DM. */
  const initGenerationRef = useRef(0);
  const projectId = project?.id;
  const openSettings = useCallback(() => {
    if (projectId != null && settingsAccess.current.canChangeSettings) setSettingsProjectId(projectId);
  }, [projectId]);

  useEffect(() => {
    setContextProps({ dmRef: dmInstance, openSettings });
    return () => setContextProps(null);
  }, [dmInstance, openSettings, setContextProps]);

  const init = useCallback(async () => {
    if (!window.LabelStudio || accessLoading) return;
    if (!window.DataManager) return;
    if (!root.current) return;
    if (!project?.id) return;
    if (dataManagerRef.current) return;

    const generation = initGenerationRef.current;

    const interactiveBacked = await discoverInteractiveBackend(api, project.id, canUseInteractiveML);

    if (generation !== initGenerationRef.current || dataManagerRef.current || !root.current) {
      return;
    }

    const created = await initializeDataManager(
      root.current,
      {
        ...props,
        appUI: dmAppUI,
        tabControls: canChangeSettings
          ? props?.tabControls
          : { add: false, delete: false, edit: false, duplicate: false, lock: false, persist: false },
        // 行内操作列的按钮级授权（审计 P1-4）：只进入标注 / 可删除。
        interfaces: {
          ...(props?.interfaces ?? {}),
          mzsRowActions: true,
          import: !accessError && canImportData(has) && props?.interfaces?.import !== false,
          export: !accessError && canExportData(has) && props?.interfaces?.export !== false,
          mzsFocus: true,
          disableMlInteractive: !canUseInteractiveML,
          disableLegacyComments: true,
          mzsRowLabel: has("annotations.create"),
          mzsRowDelete: has("tasks.delete"),
          projectSettings: settingsAccess.current.canChangeSettings,
          connectSourceStorage: false,
          labelButton: false,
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
    setDmMode(created.mode ?? "explorer");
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

    dataManager.on("settingsClicked", openSettings);

    dataManager.on("importClicked", () => {
      history.push(buildLink("/data/import", { id: params?.id ?? project?.id }));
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
  }, [projectId, accessLoading, canUseInteractiveML, openSettings]);

  const destroyDM = useCallback(() => {
    initGenerationRef.current += 1;
    if (dataManagerRef.current) {
      dataManagerRef.current.destroy();
      dataManagerRef.current = null;
    }
    setDmInstance(null);
    setDmMode("explorer");
    setDeliverySelection(null);
    setSettingsProjectId(null);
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
          <DataManagerShellSkeleton />
        </div>
      )}
      <Layout className="mzs-dm-wrapper" data-mzs-workbench={dmInstance && dmMode !== "explorer" ? dmMode : undefined}>
        {dmInstance && (
          <MzsDmBar
            dm={dmInstance}
            projectId={projectId}
            projectTitle={project?.title ?? ""}
            onCreateDelivery={(taskIds) => setDeliverySelection({ projectId, taskIds })}
          />
        )}
        {/* The node must exist before the SDK initializes and starts labeling. */}
        <div ref={root} className={cn("datamanager").toClassName()} />
      </Layout>

      {deliverySelection && deliverySelection.projectId === projectId && (
        <DmDeliveryAction
          projectId={projectId}
          projectTitle={project?.title ?? ""}
          selectedTaskIds={deliverySelection.taskIds}
          onClose={() => setDeliverySelection(null)}
        />
      )}

      {canChangeSettings && settingsProjectId != null && settingsProjectId === projectId && (
        <ProjectSettingsModal
          projectId={projectId}
          onProjectSaved={() => fetchProject(projectId, true)}
          onClose={() => setSettingsProjectId(null)}
        />
      )}
    </>
  );
};

DataManagerPage.path = "/data";
DataManagerPage.pages = {
  DataExportModal,
  DataImportModal,
};
DataManagerPage.context = ({ dmRef, openSettings }) => {
  const { t } = useI18n();
  const { project } = useProject();
  const { has, isError } = usePermissions();
  const [mode, setMode] = useState(dmRef?.mode ?? "explorer");
  const [instructionsTitle, setInstructionsTitle] = useState(null);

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

      {!isError && has("projects.change") && openSettings && (
        <Button size="small" look="outlined" onClick={openSettings} data-testid="mzs-dm-project-settings">
          {t("dm.settings")}
        </Button>
      )}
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
