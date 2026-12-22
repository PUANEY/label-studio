import { z } from "zod";
import type { ProviderConfig } from "@humansignal/app-common/blocks/StorageProviderForm/types/provider";
import { IconCloudProviderGCS } from "@humansignal/icons";

import { presignCopy, presignTtlLabel, type StorageCopy } from "./copy";

export const gcsProvider = (copy: StorageCopy): ProviderConfig => ({
  name: "gcs",
  title: "Google Cloud Storage",
  description: copy(
    "Configure your Google Cloud Storage connection for 迈智数",
    "为迈智数配置 Google Cloud Storage 连接",
  ),
  icon: IconCloudProviderGCS,
  fields: [
    {
      name: "bucket",
      type: "text",
      label: copy("Bucket Name", "存储桶名称"),
      required: true,
      schema: z.string().min(1, copy("Bucket name is required", "请输入存储桶名称")),
    },
    {
      name: "prefix",
      type: "text",
      label: copy("Bucket prefix", "存储桶前缀"),
      placeholder: "path/to/files",
      schema: z.string().optional().default(""),
      target: "export",
    },
    {
      name: "google_application_credentials",
      type: "password",
      label: copy("Google Application Credentials", "Google 应用凭据"),
      description: copy(
        "Paste the contents of credentials.json in this field OR leave it blank to use ADC.",
        "粘贴 credentials.json 的内容，或留空以使用应用默认凭据（ADC）。",
      ),
      autoComplete: "new-password",
      accessKey: true,
      schema: z.string().optional().default(""), // JSON validation could be added if needed
    },
    {
      name: "google_project_id",
      type: "text",
      label: copy("Google Project ID", "Google 项目 ID"),
      description: copy(
        "Leave blank to inherit from Google Application Credentials.",
        "留空时使用 Google 应用凭据中的项目 ID。",
      ),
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
    { fields: ["bucket"], group: copy("Location", "存储位置") },
    { fields: ["prefix"], group: copy("Location", "存储位置") },
    { fields: ["google_application_credentials"], group: copy("Credentials", "访问凭据") },
    { fields: ["google_project_id"], group: copy("Credentials", "访问凭据") },
    { fields: ["presign", "presign_ttl"], spans: [8, 4], group: copy("File access", "文件访问") },
  ],
});

export default gcsProvider;
