import { EnterpriseBadge, Message } from "@humansignal/ui";
import { IconCloudProviderAzure } from "@humansignal/icons";
import type { ProviderConfig } from "@humansignal/app-common/blocks/StorageProviderForm/types/provider";

import type { StorageCopy } from "./copy";

const azureSpiProvider = (copy: StorageCopy): ProviderConfig => ({
  name: "azure_spi",
  title: copy("Azure Blob Storage\nwith Service Principal", "Azure Blob Storage\n（服务主体）"),
  description: copy(
    "Configure your Azure Blob Storage connection using Service Principal authentication for enhanced security (proxy only)",
    "使用服务主体身份验证配置 Azure Blob Storage 连接以增强安全性（仅支持代理访问）。",
  ),
  icon: IconCloudProviderAzure,
  disabled: true,
  badge: <EnterpriseBadge>{copy("Enterprise", "企业版")}</EnterpriseBadge>,
  fields: [
    {
      name: "enterprise_info",
      type: "message",
      content: (
        <Message variant="enterprise" title={copy("Enterprise Feature", "企业版功能")}>
          {copy(
            "Azure Blob Storage with Service Principal is available in Label Studio Enterprise. ",
            "Label Studio Enterprise 支持使用服务主体连接 Azure Blob Storage。",
          )}
          <a
            href="https://docs.humansignal.com/guide/storage.html#Azure-Blob-Storage-with-Service-Principal-authentication"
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

export default azureSpiProvider;
