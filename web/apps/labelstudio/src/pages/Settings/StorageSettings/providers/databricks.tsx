import { EnterpriseBadge, Message } from "@humansignal/ui";
import { IconCloudProviderDatabricks } from "@humansignal/icons";
import type { ProviderConfig } from "@humansignal/app-common/blocks/StorageProviderForm/types/provider";

import type { StorageCopy } from "./copy";

const databricksProvider = (copy: StorageCopy): ProviderConfig => ({
  name: "databricks",
  title: copy("Databricks Files\n(UC Volumes)", "Databricks 文件\n（UC 卷）"),
  description: copy(
    "Configure your Databricks Unity Catalog Volumes connection with all required settings (proxy only)",
    "填写必填设置以连接 Databricks Unity Catalog 卷（仅支持代理访问）。",
  ),
  icon: IconCloudProviderDatabricks,
  disabled: true,
  badge: <EnterpriseBadge>{copy("Enterprise", "企业版")}</EnterpriseBadge>,
  fields: [
    {
      name: "enterprise_info",
      type: "message",
      content: (
        <Message variant="enterprise" title={copy("Enterprise Feature", "企业版功能")}>
          {copy(
            "Databricks Files (UC Volumes) is available in Label Studio Enterprise. ",
            "Label Studio Enterprise 支持 Databricks 文件（UC 卷）。",
          )}
          <a
            href="https://docs.humansignal.com/guide/storage.html#Databricks-Files-UC-Volumes"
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

export default databricksProvider;
