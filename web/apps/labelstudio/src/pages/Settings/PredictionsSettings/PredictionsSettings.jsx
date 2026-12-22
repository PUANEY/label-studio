import { useCallback, useContext, useEffect, useState } from "react";
import { Divider } from "../../../components/Divider/Divider";
import { EmptyState, Card, Spinner } from "@humansignal/ui";
import { Typography } from "@humansignal/ui";
import { IconExternal, AnnotationPredictionIcon } from "@humansignal/icons";
import { useUpdatePageTitle, createTitleFromSegments } from "@humansignal/core";
import { useAPI } from "../../../providers/ApiProvider";
import { ProjectContext } from "../../../providers/ProjectProvider";
import { PredictionsList } from "./PredictionsList";
import { ImportPredictionsExample } from "./ImportPredictionsExample";
import { useSettingsCopy } from "../settingsCopy";

export const PredictionsSettings = () => {
  const api = useAPI();
  const { project } = useContext(ProjectContext);
  const [versions, setVersions] = useState([]);
  const [loading, setLoading] = useState(false);
  const [loaded, setLoaded] = useState(false);

  const copy = useSettingsCopy();
  useUpdatePageTitle(createTitleFromSegments([project?.title, copy("Predictions Settings", "预测设置")]));

  const fetchVersions = useCallback(async () => {
    setLoading(true);
    const versions = await api.callApi("projectModelVersions", {
      params: {
        pk: project.id,
        extended: true,
      },
    });

    if (versions) setVersions(versions.static);
    setLoading(false);
    setLoaded(true);
  }, [project, setVersions]);

  useEffect(() => {
    if (project.id) {
      fetchVersions();
    }
  }, [project]);

  return (
    <section className="max-w-[42rem]">
      <Typography variant="headline" size="medium" className="mb-tight">
        {copy("Predictions", "预测")}{" "}
      </Typography>
      <div>
        {loading && <Spinner />}

        {loaded && versions.length > 0 && (
          <>
            <Typography variant="title" size="medium">
              {copy("Predictions List", "预测列表")}
            </Typography>
            <Typography size="small" className="text-neutral-content-subtler mt-base mb-wider">
              {copy(
                "List of predictions available in the project. Each card is associated with a separate model version.",
                "项目中可用的预测结果。每张卡片对应一个模型版本。",
              )}
            </Typography>
          </>
        )}

        {loaded && versions.length === 0 && (
          <Card size="compact" title="" className="bg-primary-background border-primary-border-subtler p-base">
            <EmptyState
              size="medium"
              variant="primary"
              icon={<AnnotationPredictionIcon />}
              title={copy("No predictions uploaded yet", "尚未上传预测结果")}
              description={copy(
                "Upload predictions to automatically prelabel your data and speed up annotation. Import predictions from multiple model versions to compare their performance, or connect live models from the Model page to generate predictions on demand.",
                "上传预测结果以自动预标注数据，加快标注。导入多个模型版本的预测结果以比较表现，也可以在模型页面连接模型，按需生成预测结果。",
              )}
              footer={
                !window.APP_SETTINGS?.whitelabel_is_active && (
                  <Typography variant="label" size="small" className="text-primary-link">
                    <a
                      href="https://labelstud.io/guide/predictions"
                      target="_blank"
                      rel="noopener noreferrer"
                      data-testid="predictions-help-link"
                      aria-label={copy(
                        "Learn more about predictions (opens in new window)",
                        "了解预测结果（在新窗口打开）",
                      )}
                      className="inline-flex items-center gap-tighter hover:underline"
                    >
                      {copy("Learn more", "了解更多")}
                      <IconExternal width={16} height={16} />
                    </a>
                  </Typography>
                )
              }
            />
          </Card>
        )}

        <PredictionsList project={project} versions={versions} fetchVersions={fetchVersions} />

        <ImportPredictionsExample />

        <Divider height={32} />
      </div>
    </section>
  );
};

PredictionsSettings.title = "Predictions";
PredictionsSettings.path = "/predictions";
