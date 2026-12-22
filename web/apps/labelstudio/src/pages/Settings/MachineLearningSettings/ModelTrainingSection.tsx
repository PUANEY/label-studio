import { z } from "zod";
import { Card } from "@humansignal/ui";
import {
  Form,
  FormActions,
  FormMessage,
  FormSection,
  FormToggle,
  settingsSaved,
  useAppForm,
} from "@humansignal/app-common/forms";
import { useSettingsCopy } from "../settingsCopy";

type Project = { id: number; start_training_on_annotation_update?: boolean };

const schema = z.object({ start_training_on_annotation_update: z.boolean() });

/** Whether connected models get a /train request on each annotation submission. */
export const ModelTrainingSection = ({ project, onSaved }: { project: Project; onSaved: () => void }) => {
  const copy = useSettingsCopy();
  const form = useAppForm({
    schema,
    values: { start_training_on_annotation_update: Boolean(project.start_training_on_annotation_update) },
    action: "updateProject",
    params: { pk: project.id },
    ...settingsSaved,
    onSuccess: onSaved,
  });

  return (
    <Card id="model-training-section">
      <Card.Content>
        <Form form={form}>
          <FormSection title={copy("Configuration", "配置")}>
            <FormToggle
              form={form}
              name="start_training_on_annotation_update"
              label={copy("Start model training on annotation submission", "提交标注时开始模型训练")}
              description={copy(
                "This option will send a request to /train with information about annotations. You can use this to enable an Active Learning loop. You can also manually start training through model menu in its card.",
                "启用后，系统会将标注信息发送到 /train，以支持主动学习。也可在模型卡片的菜单中手动开始训练。",
              )}
            />
          </FormSection>
          <FormMessage />
          <FormActions saveLabel={copy("Save", "保存")} data-testid="ml-settings-save-button" />
        </Form>
      </Card.Content>
    </Card>
  );
};
