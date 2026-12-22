import { EnterpriseBadge, Message } from "@humansignal/ui";
import { IconCloudProviderS3 } from "@humansignal/icons";
import type { ProviderConfig } from "@humansignal/app-common/blocks/StorageProviderForm/types/provider";

import type { StorageCopy } from "./copy";

const s3sProvider = (copy: StorageCopy): ProviderConfig => ({
  name: "s3s",
  title: copy("Amazon S3\nwith IAM Role", "Amazon S3\n（IAM 角色）"),
  description: copy(
    "Configure your AWS S3 connection using IAM role access for enhanced security (proxy only)",
    "使用 IAM 角色配置 AWS S3 连接以增强安全性（仅支持代理访问）。",
  ),
  icon: IconCloudProviderS3,
  disabled: true,
  badge: <EnterpriseBadge>{copy("Enterprise", "企业版")}</EnterpriseBadge>,
  fields: [
    {
      name: "enterprise_info",
      type: "message",
      content: (
        <Message variant="enterprise" title={copy("Enterprise Feature", "企业版功能")}>
          {copy(
            "Amazon S3 with IAM Role is available in Label Studio Enterprise. ",
            "Label Studio Enterprise 支持使用 IAM 角色连接 Amazon S3。",
          )}
          <a
            href="https://docs.humansignal.com/guide/storage.html#Set-up-an-S3-connection-with-IAM-role-access"
            target="_blank"
            rel="noopener noreferrer"
            className="underline hover:no-underline"
          >
            {copy("Learn more", "了解更多")}
          </a>
        </Message>
      ),
    },
  ],
  layout: [{ fields: ["enterprise_info"] }],
});

export default s3sProvider;
