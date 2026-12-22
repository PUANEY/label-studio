import { useCallback, useContext, useEffect, useState } from "react";
import { NavLink } from "react-router-dom";
import { Button, Typography, Spinner, EmptyState, Card, ModalWindow } from "@humansignal/ui";
import { useUpdatePageTitle, createTitleFromSegments } from "@humansignal/core";
import { ArrowSquareOutIcon, GraphIcon } from "@humansignal/icons";
import { useAPI } from "../../../providers/ApiProvider";
import { ProjectContext } from "../../../providers/ProjectProvider";
import { MachineLearningList } from "./MachineLearningList";
import { CustomBackendDialog } from "./Forms";
import { ModelTrainingSection } from "./ModelTrainingSection";
import { TestRequest } from "./TestRequest";
import { StartModelTraining } from "./StartModelTraining";
import { useSettingsCopy } from "../settingsCopy";
import "./MachineLearningSettings.prefix.css";

export const MachineLearningSettings = () => {
  const api = useAPI();
  const { project, fetchProject } = useContext(ProjectContext);
  const [backends, setBackends] = useState([]);
  const [loading, setLoading] = useState(false);
  const [loaded, setLoaded] = useState(false);

  const copy = useSettingsCopy();
  useUpdatePageTitle(createTitleFromSegments([project?.title, copy("Model Settings", "模型设置")]));

  const fetchBackends = useCallback(async () => {
    setLoading(true);
    const models = await api.callApi("mlBackends", {
      params: {
        project: project.id,
        include_static: true,
      },
    });

    if (models) setBackends(models);
    setLoading(false);
    setLoaded(true);
  }, [project, setBackends]);

  // One dialog at a time: start training, test request, or the connect/edit form.
  const [mlDialog, setMlDialog] = useState(null);
  const closeMlDialog = () => setMlDialog(null);
  const startTrainingModal = useCallback((backend) => setMlDialog({ kind: "train", backend }), []);
  const showRequestModal = useCallback((backend) => setMlDialog({ kind: "test", backend }), []);
  const showMLFormModal = useCallback((backend) => setMlDialog({ kind: "form", backend }), []);

  useEffect(() => {
    if (project.id) {
      fetchBackends();
    }
  }, [project.id]);

  return (
    <section>
      <div className="w-[42rem]">
        <Typography variant="headline" size="medium" className="mb-base">
          {copy("Model", "模型")}
        </Typography>
        {loading && <Spinner />}
        {loaded && backends.length === 0 && (
          <Card size="compact" title="" className="bg-primary-background border-primary-border-subtler p-base">
            <EmptyState
              size="medium"
              variant="primary"
              icon={<GraphIcon weight="bold" />}
              title={copy("Let's connect your first model", "连接第一个模型")}
              description={copy(
                "Connect a machine learning model to generate live predictions for your project. Compare predictions, accelerate labeling with automatic prelabeling, and direct your team to the most impactful tasks through active learning.",
                "连接机器学习模型，为项目实时生成预测结果。比较预测结果，使用自动预标注加快标注，并通过主动学习优先处理重要任务。",
              )}
              actions={
                <Button
                  variant="primary"
                  look="filled"
                  onClick={() => showMLFormModal()}
                  aria-label={copy("Add machine learning model", "添加机器学习模型")}
                >
                  {copy("Connect Model", "连接模型")}
                </Button>
              }
              footer={
                !window.APP_SETTINGS?.whitelabel_is_active && (
                  <Typography variant="label" size="small" className="text-primary-link">
                    <a
                      href="https://labelstud.io/guide/ml"
                      target="_blank"
                      rel="noopener noreferrer"
                      data-testid="ml-help-link"
                      aria-label={copy(
                        "Learn more about machine learning models (opens in new window)",
                        "了解机器学习模型（在新窗口打开）",
                      )}
                      className="inline-flex items-center gap-tighter hover:underline"
                    >
                      {copy("Learn more", "了解更多")}
                      <ArrowSquareOutIcon size={16} weight="bold" />
                    </a>
                  </Typography>
                )
              }
            />
          </Card>
        )}
        <MachineLearningList
          onEdit={(backend) => showMLFormModal(backend)}
          onTestRequest={(backend) => showRequestModal(backend)}
          onStartTraining={(backend) => startTrainingModal(backend)}
          fetchBackends={fetchBackends}
          backends={backends}
        />

        {backends.length > 0 && (
          <div className="my-wide">
            <Typography size="small" className="text-neutral-content-subtler">
              {copy(
                "A connected model has been detected! If you wish to fetch predictions from this model, please follow these steps:",
                "检测到已连接的模型。若要获取此模型的预测结果，请按以下步骤操作：",
              )}
            </Typography>
            <Typography size="small" className="text-neutral-content-subtler mt-base">
              {copy(
                <>
                  1. Navigate to the <i>Data Manager</i>.
                </>,
                <>
                  1. 打开<i>数据管理器</i>。
                </>,
              )}
            </Typography>
            <Typography size="small" className="text-neutral-content-subtler mt-tighter">
              {copy("2. Select the desired tasks.", "2. 选择所需任务。")}
            </Typography>
            <Typography size="small" className="text-neutral-content-subtler mt-tighter">
              {copy(
                <>
                  3. Click on <i>Batch predictions</i> from the <i>Actions</i> menu.
                </>,
                <>
                  3. 在<i>操作</i>菜单中选择<i>批量预测</i>。
                </>,
              )}
            </Typography>
            <Typography size="small" className="text-neutral-content-subtler mt-base">
              {copy(
                "If you want to use the model predictions for prelabeling, please configure this in the ",
                "若要使用模型的预测结果进行预标注，请前往",
              )}
              <NavLink to="annotation" className="hover:underline">
                {copy("Annotation settings", "标注设置")}
              </NavLink>
              {copy(".", "进行配置。")}
            </Typography>
          </div>
        )}

        {backends.length > 0 && <ModelTrainingSection project={project} onSaved={() => fetchProject()} />}
      </div>
      <ModalWindow
        open={mlDialog?.kind === "train" || mlDialog?.kind === "test"}
        onOpenChange={(open) => !open && closeMlDialog()}
        title={
          mlDialog?.kind === "train" ? copy("Start Model Training", "开始模型训练") : copy("Test Request", "测试请求")
        }
        size="medium"
        dataTestId="ml-settings-modal"
      >
        {mlDialog?.kind === "train" && <StartModelTraining backend={mlDialog.backend} />}
        {mlDialog?.kind === "test" && <TestRequest backend={mlDialog.backend} />}
      </ModalWindow>
      {mlDialog?.kind === "form" && (
        <CustomBackendDialog
          open
          action={mlDialog.backend ? "updateMLBackend" : "addMLBackend"}
          backend={mlDialog.backend}
          project={project}
          onClose={closeMlDialog}
          onSubmit={() => {
            fetchBackends();
            closeMlDialog();
          }}
        />
      )}
    </section>
  );
};

MachineLearningSettings.title = "Model";
MachineLearningSettings.path = "/ml";
