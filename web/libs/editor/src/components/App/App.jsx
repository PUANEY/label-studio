/**
 * Libraries
 */
import React, { Component } from "react";
import { Result } from "antd";
import { getEnv, getRoot } from "mobx-state-tree";
import { observer, Provider } from "mobx-react";
import { QueryClientProvider } from "@tanstack/react-query";

/**
 * Core
 */
import { CommentsOverlay } from "../InteractiveOverlays/CommentsOverlay";
import { TreeValidation } from "../TreeValidation/TreeValidation";

/**
 * Tags
 */
import "../../tags/object";
import "../../tags/control";
import "../../tags/visual";
import "../../tags/Custom";

/**
 * Utils and common components
 */
import { Space } from "../../common/Space/Space";
import { Button, EmptyState, Spinner } from "@humansignal/ui";
import { AnnotationSubmittedIcon, IconCheck } from "@humansignal/icons";
import { isStarterCloudPlan, ff } from "@humansignal/core";
import { useI18n } from "../../i18n";
import { useEditorMessages } from "../../utils/messages";
import { cn } from "../../utils/bem";
import { guidGenerator } from "../../utils/unique";
import { isDefined } from "../../utils/utilities";
import { queryClient } from "@humansignal/core/lib/utils/query-client";
import { ToastProvider, ToastViewport } from "@humansignal/ui";

/**
 * Components
 */
import { Annotation } from "./Annotation";
import { BottomBar } from "../BottomBar/BottomBar";
import Debug from "../Debug";
import { InfoModalRoot } from "../Infomodal/InfoModalRoot";
import { InstructionsModal } from "../InstructionsModal/InstructionsModal";
import { RelationsOverlay } from "../InteractiveOverlays/RelationsOverlay";
import Settings from "../Settings/Settings";
import { SideTabsPanels } from "../SidePanels/TabPanels/SideTabsPanels";
import { TopBar } from "../TopBar/TopBar";
import { ClassicVerticalLayoutNudge } from "../TopBar/ClassicVerticalLayoutNudge";
import { CompareAllHeader } from "../TopBar/CompareAllHeader";
import { ClassicAnnotationsSidebar } from "./ClassicAnnotationsSidebar";
import { ViewAll } from "./ViewAll";

/**
 * Styles
 */
import "./App.prefix.css";

/**
 * Check if annotation has any tag that should be rendered in sidebar
 * Used to conditionally show the custom tab in the side panel
 * @returns {boolean|string} - false or the title of the tab that should be rendered in sidebar
 */
const hasTagInSidebar = (annotation) => {
  if (!annotation?.names) return false;
  for (const tag of annotation.names.values()) {
    if (tag.renderInSidebar) {
      return tag.sidebar;
    }
  }
  return false;
};

// Subscribe at the leaves: rerendering App would also remount its keyed relations overlay.
const EditorStatus = observer(({ store, status }) => {
  const { t } = useI18n();
  const { messages } = getEnv(store);
  const queueComplete = status === "NO_NEXT_TASK";
  const submitted = status === "DONE";
  const description = submitted
    ? "editor.messages.submitted"
    : queueComplete
      ? "editor.messages.queue_complete"
      : "editor.messages.viewed_all";
  return (
    <div
      className={cn("editor").toClassName()}
      style={
        queueComplete
          ? {
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              flexDirection: "column",
              paddingBottom: "30vh",
            }
          : undefined
      }
    >
      {status === "NO_ACCESS" ? (
        <Result status="warning" title={messages.NO_ACCESS} />
      ) : (
        <EmptyState
          variant="positive"
          icon={submitted ? <AnnotationSubmittedIcon /> : <IconCheck />}
          title={messages[status]}
          description={t(description)}
          actions={
            queueComplete && store.taskHistory.length > 0 ? (
              <Button
                onClick={(e) => store.prevTask(e, true)}
                variant="primary"
                aria-label={t("editor.messages.previous")}
                data-testid="editor-empty-queue-previous-task"
              >
                {t("editor.messages.go_previous")}
              </Button>
            ) : undefined
          }
          data-testid={queueComplete ? "editor-empty-queue" : undefined}
        />
      )}
    </div>
  );
});

const TaskLoader = () => {
  const { t } = useI18n();
  return <Spinner size="large" fill label={t("editor.messages.loading")} />;
};

const TaskName = ({ id }) => {
  const { t } = useI18n();
  return (
    <span>
      {t("editor.entities.task")} #{id}
    </span>
  );
};

const EditorInstructions = ({ review, ...props }) => {
  const { t } = useI18n();
  return (
    <InstructionsModal
      {...props}
      title={t(review ? "editor.messages.review_instructions" : "editor.messages.labeling_instructions")}
    />
  );
};

/**
 * App
 */
class App extends Component {
  relationsRef = React.createRef();

  componentDidMount() {
    // Hack to activate app hotkeys
    window.blur();
    document.body.focus();
  }

  renderConfigValidationException(_store) {
    return (
      <div className={cn("main-view").toClassName()}>
        <div className={cn("main-view").elem("annotation").toClassName()}>
          <TreeValidation errors={this.props.store.annotationStore.validation} />
        </div>
      </div>
    );
  }

  _renderUI(root, as) {
    if (as.viewingAll && getRoot(as).hasInterface("annotations:view-all")) {
      return this.renderAllAnnotations();
    }

    return (
      <div
        key={(as.selectedHistory ?? as.selected)?.id}
        className={cn("main-view").toClassName()}
        onScrollCapture={this._notifyScroll}
      >
        <div className={cn("main-view").elem("annotation").toClassName()}>
          {<Annotation root={root} annotation={as.selected} />}
          {this.renderRelations(as.selected)}
          {this.renderCommentsOverlay(as.selected)}
        </div>
      </div>
    );
  }

  _renderInfobar(as) {
    const { id, queue } = getRoot(as).task;

    return (
      <Space className={cn("main-view").elem("infobar").toClassName()} size="small">
        <TaskName id={id} />

        {queue && <span>{queue}</span>}
      </Space>
    );
  }

  renderAllAnnotations() {
    const as = this.props.store.annotationStore;
    // Order matches AnnotationsCarousel: predictions then annotations (each list is newest-first from the API).
    const entities = [...as.predictions, ...as.annotations];

    return <ViewAll store={as} annotations={entities} root={as.root} />;
  }

  renderRelations(selectedStore) {
    const store = selectedStore.relationStore;
    const taskData = this.props.store.task?.data;

    return (
      <RelationsOverlay
        key={guidGenerator()}
        store={store}
        ref={this.relationsRef}
        tags={selectedStore.names}
        taskData={taskData}
      />
    );
  }

  renderCommentsOverlay(selectedAnnotation) {
    const { store } = this.props;
    const { commentStore } = store;

    if (!store.hasInterface("annotations:comments") || !commentStore.isCommentable) return null;
    return <CommentsOverlay commentStore={commentStore} annotation={selectedAnnotation} />;
  }

  render() {
    const { store } = this.props;
    const as = store.annotationStore;
    const root = as.selected && as.selected.root;
    const { settings } = store;

    // Full-page blocking states — no annotation context exists yet.
    // Annotation-level hydration (stub selected, isLoading=true) falls through so the
    // sidebar stays visible and only the main canvas area shows the loading indicator.
    if (store.isLoading && !as.selected) return <TaskLoader />;

    if (store.noTask) return <EditorStatus store={store} status="NO_NEXT_TASK" />;

    if (store.noAccess) return <EditorStatus store={store} status="NO_ACCESS" />;

    if (store.labeledSuccess) return <EditorStatus store={store} status="DONE" />;

    if (!root && !store.isLoading) return <EditorStatus store={store} status="NO_COMP_LEFT" />;

    const viewingAll = as.viewingAll;

    // tags can be styled in config when user is awaiting for suggestions from ML backend
    const mainContent = (
      <div
        className={cn("main-content")
          .mix(...(store.awaitingSuggestions ? ["requesting"] : []))
          .toClassName()}
      >
        {store.isLoading ? (
          <TaskLoader />
        ) : as.validation === null ? (
          this._renderUI(as.selectedHistory?.root ?? root, as)
        ) : (
          this.renderConfigValidationException(store)
        )}
      </div>
    );

    const isBulkMode = !isStarterCloudPlan() && store.hasInterface("annotation:bulk");
    const isVertical =
      ff.isActive(ff.FF_FIT_ANNOTATIONS_VERTICAL_LAYOUT) && settings.annotationsListLayout === "vertical";
    const showVerticalSidebar = isVertical && store.hasInterface("topbar") && !viewingAll && !isBulkMode;

    const wrapperContent =
      isBulkMode || !store.hasInterface("side-column") ? (
        <>
          {mainContent}
          {store.hasInterface("topbar") && <BottomBar store={store} />}
        </>
      ) : (
        <SideTabsPanels
          panelsHidden={viewingAll}
          currentEntity={as.selectedHistory ?? as.selected}
          regions={as.selected.regionStore}
          showComments={store.hasInterface("annotations:comments")}
          showCustomTab={hasTagInSidebar(as.selected)}
          focusTab={store.commentStore.tooltipMessage ? "comments" : null}
          focusRequest={store.commentStore.panelFocusRequest}
          hostPanel={store.hostPanel}
          hostPanelFocusRequest={store.hostPanelFocusRequest}
        >
          {mainContent}
          {store.hasInterface("topbar") && <BottomBar store={store} />}
        </SideTabsPanels>
      );

    return (
      <div className={cn("editor").mod({ fullscreen: settings.fullscreen }).toClassName()} ref={null}>
        <QueryClientProvider client={queryClient}>
          <Settings store={store} />
          <Provider store={store}>
            <ClassicVerticalLayoutNudge store={store}>
              <ToastProvider>
                <InfoModalRoot />
                <EditorInstructions
                  visible={store.showingDescription}
                  onCancel={() => store.toggleDescription()}
                  review={store.hasInterface("review")}
                >
                  {store.description}
                </EditorInstructions>

                {isDefined(store) &&
                  store.hasInterface("topbar") &&
                  (isVertical && viewingAll ? (
                    <CompareAllHeader store={store} />
                  ) : !showVerticalSidebar ? (
                    <TopBar store={store} />
                  ) : null)}
                <div
                  className={cn("wrapper")
                    .mod({
                      viewAll: viewingAll,
                      bsp: settings.effectiveBottomSidePanel,
                      showingBottomBar: true,
                      annotationsSidebar: showVerticalSidebar,
                    })
                    .toClassName()}
                >
                  {showVerticalSidebar && <ClassicAnnotationsSidebar store={store} />}
                  {showVerticalSidebar ? (
                    <div className={cn("wrapper").elem("main").toClassName()}>{wrapperContent}</div>
                  ) : (
                    wrapperContent
                  )}
                </div>
                <ToastViewport />
              </ToastProvider>
            </ClassicVerticalLayoutNudge>
          </Provider>
          {store.hasInterface("debug") && <Debug store={store} />}
        </QueryClientProvider>
      </div>
    );
  }

  _notifyScroll = () => {
    if (this.relationsRef.current) {
      this.relationsRef.current.onResize();
    }
  };
}

const ObservedApp = observer(App);

export default function EditorApp(props) {
  useEditorMessages(getEnv(props.store));
  return <ObservedApp {...props} />;
}
