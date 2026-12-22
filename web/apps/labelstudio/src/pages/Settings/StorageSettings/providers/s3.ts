import { z } from "zod";
import type { ProviderConfig } from "@humansignal/app-common/blocks/StorageProviderForm/types/provider";
import { IconCloudProviderS3 } from "@humansignal/icons";

import { presignCopy, presignTtlLabel, type StorageCopy } from "./copy";

export const s3Provider = (copy: StorageCopy): ProviderConfig => ({
  name: "s3",
  title: "Amazon S3",
  description: copy("Configure your AWS S3 connection for 迈智数", "为迈智数配置 AWS S3 连接"),
  icon: IconCloudProviderS3,
  fields: [
    {
      name: "bucket",
      type: "text",
      label: copy("Bucket Name", "存储桶名称"),
      required: true,
      placeholder: "my-storage-bucket",
      schema: z.string().min(1, copy("Bucket name is required", "请输入存储桶名称")),
    },
    {
      name: "region_name",
      type: "text",
      label: copy("Region Name", "区域名称"),
      placeholder: copy("us-east-1 (default)", "us-east-1（默认）"),
      schema: z.string().optional().default(""),
    },
    {
      name: "s3_endpoint",
      type: "text",
      label: copy("S3 Endpoint", "S3 终端节点"),
      placeholder: copy("https://s3.amazonaws.com (default)", "https://s3.amazonaws.com（默认）"),
      schema: z.string().optional().default(""),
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
      name: "aws_access_key_id",
      type: "password",
      label: copy("Access Key ID", "访问密钥 ID"),
      required: true,
      placeholder: "AKIAIOSFODNN7EXAMPLE",
      autoComplete: "off",
      accessKey: true,
      schema: z.string().min(1, copy("Access Key ID is required", "请输入访问密钥 ID")),
    },
    {
      name: "aws_secret_access_key",
      type: "password",
      label: copy("Secret Access Key", "秘密访问密钥"),
      required: true,
      placeholder: "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
      autoComplete: "new-password",
      accessKey: true,
      schema: z.string().min(1, copy("Secret Access Key is required", "请输入秘密访问密钥")),
    },
    {
      name: "aws_session_token",
      type: "password",
      label: copy("Session Token", "会话令牌"),
      placeholder: copy("Session token (optional)", "会话令牌（可选）"),
      autoComplete: "new-password",
      accessKey: true,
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
    { fields: ["bucket", "region_name"], spans: [8, 4], group: copy("Location", "存储位置") },
    { fields: ["s3_endpoint"], group: copy("Location", "存储位置") },
    { fields: ["prefix"], group: copy("Location", "存储位置") },
    { fields: ["aws_access_key_id", "aws_secret_access_key"], group: copy("Credentials", "访问凭据") },
    { fields: ["aws_session_token"], group: copy("Credentials", "访问凭据") },
    { fields: ["presign", "presign_ttl"], spans: [8, 4], group: copy("File access", "文件访问") },
  ],
});
