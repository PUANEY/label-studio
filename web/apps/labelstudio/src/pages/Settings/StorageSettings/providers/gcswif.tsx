import { EnterpriseBadge, Message } from "@humansignal/ui";
import { IconCloudProviderGCS } from "@humansignal/icons";
import type { ProviderConfig } from "@humansignal/app-common/blocks/StorageProviderForm/types/provider";

import type { StorageCopy } from "./copy";

const gcsWifProvider = (copy: StorageCopy): ProviderConfig => ({
  name: "gcswif",
  title: copy("Google Cloud Storage\n(WIF Auth)", "Google Cloud Storage\n（WIF 身份验证）"),
  description: copy(
    "Configure your Google Cloud Storage connection with Workload Identity Federation authentication (proxy only)",
    "使用工作负载身份联合（WIF）配置 Google Cloud Storage 连接（仅支持代理访问）。",
  ),
  icon: IconCloudProviderGCS,
  disabled: true,
  badge: <EnterpriseBadge>{copy("Enterprise", "企业版")}</EnterpriseBadge>,
  fields: [
    {
      name: "enterprise_info",
      type: "message",
      content: (
        <Message variant="enterprise" title={copy("Enterprise Feature", "企业版功能")}>
          {copy(
            "Google Cloud Storage with Workload Identity Federation is available in Label Studio Enterprise. ",
            "Label Studio Enterprise 支持使用工作负载身份联合（WIF）连接 Google Cloud Storage。",
          )}
          <a
            href="https://docs.humansignal.com/guide/storage.html#Google-Cloud-Storage-with-Workload-Identity-Federation-WIF"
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

export default gcsWifProvider;
