import { Message } from "@humansignal/ui";
import { FormInput, FormSection, FormToggle, formStack } from "../../../forms";
import { ProviderForm } from "../components/provider-form";
import type { ProviderConfig } from "../types/common";
import type { StorageForm, StorageTarget } from "../values";
import { useStorageCopy } from "../storageCopy";

interface ProviderDetailsStepProps {
  form: StorageForm;
  /** The chosen provider's name, for the message when it is not one the wizard knows. */
  provider?: string;
  config?: ProviderConfig;
  isEditMode?: boolean;
  target?: StorageTarget;
}

export const ProviderDetailsStep = ({
  form,
  provider,
  config,
  isEditMode = false,
  target,
}: ProviderDetailsStepProps) => {
  const copy = useStorageCopy();
  if (!config) {
    return (
      <Message variant="negative">
        {provider
          ? copy(`Unknown provider: ${provider}`, `未知存储服务商：${provider}`)
          : copy("No provider selected", "尚未选择存储服务商")}
      </Message>
    );
  }

  return (
    <div className={formStack}>
      <FormInput
        form={form}
        name="title"
        label={copy("Storage Title", "存储名称")}
        description={copy(
          "This name will help you identify this connection in your project",
          "此名称用于在项目中识别此存储连接",
        )}
        placeholder={copy(
          "Enter a descriptive name (e.g., 'Legal Documents', 'Training Data')",
          "输入易于识别的名称（如「法律文档」或「训练数据」）",
        )}
        required
      />

      <ProviderForm form={form} provider={config} isEditMode={isEditMode} target={target} />

      {target === "export" && (
        <FormToggle
          form={form}
          name="can_delete_objects"
          label={copy("Can delete objects from storage", "允许从存储中删除对象")}
          description={copy(
            "If unchecked, annotations will not be deleted from storage",
            "关闭后，系统不会从存储中删除标注结果",
          )}
        />
      )}
    </div>
  );
};
