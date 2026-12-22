import { z } from "zod";
import type { ProviderConfig } from "@humansignal/app-common/blocks/StorageProviderForm/types/provider";
import { IconFolderOpen } from "@humansignal/icons";
import { Message } from "@humansignal/ui";
import type { StorageCopy } from "./copy";

const localFilesDocumentRoot =
  typeof window === "undefined" ? undefined : window.APP_SETTINGS?.local_files_document_root;
const localFilesServingEnabled =
  typeof window === "undefined" ? true : window.APP_SETTINGS?.local_files_serving_enabled !== false;
const isCommunityEdition =
  typeof window === "undefined" ? false : window.APP_SETTINGS?.version?.edition === "Community";
const trimTrailingSeparators = (value?: string) => value?.replace(/[/\\]+$/, "");
const defaultPathExample = localFilesDocumentRoot
  ? `${trimTrailingSeparators(localFilesDocumentRoot)}/your-subdirectory`
  : undefined;

const localFilesServingWarning = (copy: StorageCopy) => {
  if (localFilesServingEnabled) return null;
  return (
    <>
      <Message variant="negative" title={copy("Local file serving is disabled", "本地文件服务已禁用")}>
        {copy(
          'Set the "LOCAL_FILES_SERVING_ENABLED" environment variable to "true" and restart 迈智数 to enable Local Files storage. See the documentation for details: ',
          "将环境变量 LOCAL_FILES_SERVING_ENABLED 设为 true，然后重启迈智数，即可使用本地文件存储。详情请参阅：",
        )}
        <a href="https://labelstud.io/guide/storage.html#Local-storage" target="_blank" rel="noreferrer">
          {copy("Local Storage documentation", "本地存储文档")}
        </a>
      </Message>
      {isCommunityEdition && (
        <Message variant="primary" className="mt-tight">
          {copy(
            'Tip: Create a "mydata" or "label-studio-data" directory next to the command you use to run 迈智数 and local file serving will be enabled automatically. If you run the Docker image, the app starts in "/label-studio", so you can bind-mount your host folder to "/label-studio/mydata" or "/label-studio/label-studio-data" inside the container to enable local file serving without extra configuration.',
            "提示：在运行迈智数命令的目录中创建 mydata 或 label-studio-data 目录，即可自动启用本地文件服务。如果使用 Docker 镜像，应用会在 /label-studio 中启动。将宿主机目录绑定挂载到容器内的 /label-studio/mydata 或 /label-studio/label-studio-data，即可启用本地文件服务，无需额外配置。",
          )}
        </Message>
      )}
    </>
  );
};

export const localFilesProvider = (copy: StorageCopy): ProviderConfig => {
  const pathSchema = z.string().min(1, copy("Path is required", "请输入路径"));
  return {
    name: "localfiles",
    title: copy("Local Files", "本地文件"),
    description: copy("Configure your local file storage connection for 迈智数", "为迈智数配置本地文件存储连接"),
    icon: () => (
      <IconFolderOpen
        width={40}
        height={40}
        style={{
          color: "var(--color-accent-canteloupe-base)",
          filter: "drop-shadow(0px 0px 12px var(--color-accent-canteloupe-base))",
        }}
      />
    ),
    fields: [
      {
        name: "serving_warning",
        type: "message",
        content: () => localFilesServingWarning(copy),
      },
      {
        name: "path",
        type: "text",
        label: copy("Absolute local path", "本地绝对路径"),
        required: true,
        placeholder: defaultPathExample || "/data/my-folder/subdirectory",
        schema: defaultPathExample ? pathSchema.default(defaultPathExample) : pathSchema,
        defaultValue: defaultPathExample,
        description: copy(
          `This path must be an absolute path on the host machine where 迈智数 is running and start with \n"${localFilesDocumentRoot}" (LOCAL_FILES_DOCUMENT_ROOT).`,
          `请输入运行迈智数的主机上的绝对路径，路径必须以\n“${localFilesDocumentRoot ?? "LOCAL_FILES_DOCUMENT_ROOT"}”开头。`,
        ),
      },
    ],
    layout: [{ fields: ["serving_warning"] }, { fields: ["path"] }],
  };
};

export default localFilesProvider;
