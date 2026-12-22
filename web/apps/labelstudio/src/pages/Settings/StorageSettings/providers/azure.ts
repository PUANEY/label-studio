import type { ProviderConfig } from "@humansignal/app-common/blocks/StorageProviderForm/types/provider";
import { IconCloudProviderAzure } from "@humansignal/icons";
import { z } from "zod";

import { presignCopy, presignTtlLabel, type StorageCopy } from "./copy";

export const azureProvider = (copy: StorageCopy): ProviderConfig => ({
  name: "azure",
  title: "Azure Blob Storage",
  description: copy("Configure your Azure Blob Storage connection for 迈智数", "为迈智数配置 Azure Blob Storage 连接"),
  icon: IconCloudProviderAzure,
  fields: [
    {
      name: "container",
      type: "text",
      label: copy("Container Name", "容器名称"),
      required: true,
      placeholder: "my-azure-container",
      schema: z.string().min(1, copy("Container name is required", "请输入容器名称")),
    },
    {
      name: "prefix",
      type: "text",
      label: copy("Bucket prefix", "容器前缀"),
      placeholder: "path/to/files",
      schema: z.string().optional().default(""),
      target: "export",
    },
    {
      name: "account_name",
      type: "password",
      label: copy("Account Name", "账户名称"),
      autoComplete: "off",
      accessKey: true,
      placeholder: "mystorageaccount",
      schema: z.string().optional().default(""),
    },
    {
      name: "account_key",
      type: "password",
      label: copy("Account Key", "账户密钥"),
      autoComplete: "new-password",
      accessKey: true,
      placeholder: copy("Your storage account key", "请输入存储账户密钥"),
      schema: z.string().optional().default(""),
    },
    {
      name: "presign",
      type: "toggle",
      ...presignCopy(copy),
      schema: z.boolean().default(true),
      target: "import",
      resetConnection: false,
    },
    {
      name: "presign_ttl",
      type: "counter",
      label: presignTtlLabel(copy),
      min: 1,
      max: 10080,
      step: 1,
      schema: z.number().min(1).max(10080).default(15),
      target: "import",
      resetConnection: false,
      dependsOn: {
        field: "presign",
        value: true,
      },
    },
  ],
  layout: [
    { fields: ["container"], group: copy("Location", "存储位置") },
    { fields: ["prefix"], group: copy("Location", "存储位置") },
    { fields: ["account_name", "account_key"], group: copy("Credentials", "访问凭据") },
    { fields: ["presign", "presign_ttl"], spans: [8, 4], group: copy("File access", "文件访问") },
  ],
});

export default azureProvider;
