import { z } from "zod";
import type { ProviderConfig } from "@humansignal/app-common/blocks/StorageProviderForm/types/provider";
import { IconCloudProviderRedis } from "@humansignal/icons";

import type { StorageCopy } from "./copy";

export const redisProvider = (copy: StorageCopy): ProviderConfig => ({
  name: "redis",
  title: copy("Redis Storage", "Redis 存储"),
  description: copy("Configure your Redis storage connection for 迈智数", "为迈智数配置 Redis 存储连接"),
  icon: IconCloudProviderRedis,
  fields: [
    {
      name: "db",
      type: "text",
      label: copy("Database Number (db)", "数据库编号（db）"),
      placeholder: "1",
      schema: z.string().default("1"),
    },
    {
      name: "password",
      type: "password",
      label: copy("Password", "密码"),
      autoComplete: "new-password",
      placeholder: copy("Your redis password", "请输入 Redis 密码"),
      schema: z.string().optional().default(""),
    },
    {
      name: "host",
      type: "text",
      label: copy("Host", "主机"),
      required: true,
      placeholder: "redis://example.com",
      schema: z.string().min(1, copy("Host is required", "请输入主机")),
    },
    {
      name: "port",
      type: "text",
      label: copy("Port", "端口"),
      placeholder: "6379",
      schema: z.string().default("6379"),
    },
    {
      name: "prefix",
      type: "text",
      label: copy("Bucket prefix", "存储桶前缀"),
      placeholder: "path/to/files",
      schema: z.string().optional().default(""),
      target: "export",
    },
  ],
  layout: [{ fields: ["host", "port", "db", "password"], spans: [4, 2, 3, 3] }, { fields: ["prefix"] }],
});

export default redisProvider;
