import { Message } from "@humansignal/ui";
import { FormInput, FormNumberInput, FormSelect, FormTextArea, FormToggle } from "../../../forms";
import type { FieldDefinition } from "../types/common";
import { isFieldRequired } from "../types/provider";
import { isDisabledByDependency, type StorageForm, type StorageValues } from "../values";
import { useStorageCopy } from "../storageCopy";

const ZH_LABELS: Record<string, string> = {
  "Absolute local path": "本地绝对路径",
  "Access Key ID": "访问密钥 ID",
  "Account Key": "账户密钥",
  "Account Name": "账户名称",
  "Bucket Name": "存储桶名称",
  "Bucket prefix": "存储桶前缀",
  "Container Name": "容器名称",
  "Database Number (db)": "数据库编号（db）",
  "Expire pre-signed URLs (minutes)": "预签名 URL 有效期（分钟）",
  "Google Application Credentials": "Google 应用凭据",
  "Google Project ID": "Google 项目 ID",
  Host: "主机",
  Password: "密码",
  Port: "端口",
  "Region Name": "区域名称",
  "S3 Endpoint": "S3 端点",
  "Secret Access Key": "访问密钥内容",
  "Session Token": "会话令牌",
  "Use pre-signed URLs (On) / Proxy through the platform (Off)": "使用预签名 URL（开启）/ 通过平台代理（关闭）",
};

interface FieldRendererProps {
  form: StorageForm;
  field: FieldDefinition;
  /** The form's current values, for the rules that depend on other fields. */
  values: StorageValues;
  isEditMode?: boolean;
}

/** One field of a provider, bound to the wizard's form. A hidden field has no control: the form holds its value. */
export const FieldRenderer = ({ form, field, values, isEditMode = false }: FieldRendererProps) => {
  const copy = useStorageCopy();
  const required = isFieldRequired(field, isEditMode, values);
  const disabled = Boolean(field.readOnly) || isDisabledByDependency(field, values);
  const common = {
    form,
    name: field.name,
    label: copy(field.label, ZH_LABELS[field.label] ?? field.label),
    description: field.description,
    required,
    disabled,
  };

  switch (field.type) {
    case "hidden":
      return null;
    case "text":
    case "password":
      return (
        <FormInput
          {...common}
          type={field.type}
          placeholder={field.placeholder}
          autoComplete={field.autoComplete}
          // The API never sends a secret back: a stored one shows as saved until the user chooses to replace it.
          storedSecret={isEditMode && Boolean(field.accessKey)}
        />
      );
    case "textarea":
      return <FormTextArea {...common} placeholder={field.placeholder} autoComplete={field.autoComplete} />;
    case "number":
      return (
        <FormNumberInput
          {...common}
          min={field.min}
          max={field.max}
          step={field.step}
          placeholder={field.placeholder}
          stepper="none"
        />
      );
    case "counter":
      return <FormNumberInput {...common} min={field.min ?? 0} max={field.max} step={field.step ?? 1} />;
    case "select":
      return <FormSelect {...common} options={field.options ?? []} placeholder={field.placeholder} />;
    case "toggle":
      return <FormToggle {...common} />;
    default:
      return <Message variant="negative">Unknown field type: {String(field.type)}</Message>;
  }
};
