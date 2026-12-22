import { z } from "zod";
import { Card, Typography } from "@humansignal/ui";
import { createTitleFromSegments, useUpdatePageTitle } from "@humansignal/core";
import { useContext, useEffect, useState } from "react";
import {
  Form,
  FormActions,
  formDependent,
  FormMessage,
  FormSection,
  FormSelect,
  FormTextArea,
  FormToggle,
  settingsSaved,
  useAppForm,
  useFormValue,
} from "@humansignal/app-common/forms";
import { useAPI } from "../../providers/ApiProvider";
import { ProjectContext } from "../../providers/ProjectProvider";
import { useSettingsCopy } from "./settingsCopy";

type Project = {
  id: number;
  title?: string;
  show_instruction?: boolean;
  expert_instruction?: string;
  show_collab_predictions?: boolean;
  model_version?: string | null;
};

type ModelOption =
  | { value: string; group: "Models"; state: string }
  | { value: string; group: "Predictions"; count: number };

const schema = z.object({
  show_instruction: z.boolean(),
  expert_instruction: z.string(),
  show_collab_predictions: z.boolean(),
  model_version: z.string().nullable(),
});

/** The live models and the stored prediction sets of the project, as options of one Select. */
const useModelVersionOptions = (projectId: number, enabled: boolean) => {
  const api = useAPI();
  const [state, setState] = useState<{ loading: boolean; options: ModelOption[] }>({ loading: true, options: [] });

  useEffect(() => {
    if (!enabled || !projectId) return;
    let current = true;
    setState((previous) => ({ ...previous, loading: true }));
    api
      .callApi<any>("projectModelVersions", {
        params: { pk: projectId, extended: true, include_live_models: true },
      })
      .then((versions) => {
        if (!current) return;
        const live = (versions?.live ?? []).map((item: any) => ({
          group: "Models" as const,
          value: item.title,
          state: item.readable_state,
        }));
        const stored = (versions?.static ?? []).map((item: any) => ({
          group: "Predictions" as const,
          value: item.model_version,
          count: item.count,
        }));
        setState({ loading: false, options: [...live, ...stored] });
      });
    return () => {
      current = false;
    };
  }, [api, enabled, projectId]);

  return state;
};

export const AnnotationSettings = () => {
  const context = useContext(ProjectContext);
  const project = context.project as Project;
  const { fetchProject } = context;

  const copy = useSettingsCopy();
  const heading = copy("Annotation Settings", "标注设置");
  useUpdatePageTitle(createTitleFromSegments([project?.title, heading]));

  const form = useAppForm({
    schema,
    values: {
      show_instruction: Boolean(project.show_instruction),
      expert_instruction: project.expert_instruction ?? "",
      show_collab_predictions: Boolean(project.show_collab_predictions),
      model_version: project.model_version || null,
    },
    action: "updateProject",
    params: { pk: project.id },
    // The model is part of the request only while predictions prelabel tasks, as its field shows only then.
    prepareData: ({ model_version, ...values }) =>
      values.show_collab_predictions ? { ...values, model_version: model_version ?? "" } : values,
    ...settingsSaved,
    onSuccess: () => fetchProject(project.id, true),
  });
  const usePredictions = useFormValue(form, "show_collab_predictions");
  const models = useModelVersionOptions(project.id, Boolean(usePredictions));
  const options = models.options.map((option) => ({
    value: option.value,
    group: option.group === "Models" ? copy("Models", "模型") : copy("Predictions", "预测结果"),
    label:
      option.group === "Models"
        ? `${option.value} (${option.state})`
        : copy(`${option.value} (${option.count} predictions)`, `${option.value}（${option.count} 条预测）`),
  }));

  return (
    <div className="flex w-full max-w-[40rem] flex-col gap-wide">
      <Typography variant="headline" size="medium">
        {heading}
      </Typography>
      <Card>
        <Card.Content>
          <Form form={form}>
            <FormSection
              title={copy("Labeling Instructions", "标注说明")}
              description={copy(
                "Write instructions to help users complete labeling tasks. The instruction field supports HTML markup and it allows use of images, iframes (pdf).",
                "编写说明，帮助用户完成标注任务。说明支持 HTML、图片及用于显示 PDF 的 iframe。",
              )}
            >
              <FormToggle form={form} name="show_instruction" label={copy("Show before labeling", "在标注前显示")} />
              <FormTextArea
                form={form}
                name="expert_instruction"
                aria-label={copy("Labeling instructions", "标注说明")}
                rows={5}
              />
            </FormSection>
            <FormSection title={copy("Prelabeling", "预标注")}>
              <FormToggle
                form={form}
                name="show_collab_predictions"
                label={copy("Use predictions to prelabel tasks", "使用预测结果预标注任务")}
                description={copy(
                  "Enable and select which set of predictions to use for prelabeling.",
                  "启用后，选择用于预标注的预测结果。",
                )}
              />
              {usePredictions && (
                <div className={formDependent}>
                  <FormSelect
                    form={form}
                    name="model_version"
                    label={copy(
                      "Select which predictions or which model you want to use:",
                      "选择要使用的预测结果或模型：",
                    )}
                    options={options}
                    groupBy="group"
                    isLoading={models.loading}
                    disabled={!models.loading && models.options.length === 0}
                    placeholder={
                      !models.loading && models.options.length === 0
                        ? copy("No model or predictions available", "没有可用的模型或预测结果")
                        : copy("Please select model or predictions", "请选择模型或预测结果")
                    }
                  />
                </div>
              )}
            </FormSection>
            <FormMessage />
            <FormActions saveLabel={copy("Save", "保存")} data-testid="annotation-settings-save-button" />
          </Form>
        </Card.Content>
      </Card>
    </div>
  );
};

AnnotationSettings.title = "Annotation";
AnnotationSettings.path = "/annotation";
