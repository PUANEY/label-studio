import { useState } from "react";
import { format } from "date-fns/esm";
import { Button, CodeBlock, Space, Tooltip, ModalWindow, Typography } from "@humansignal/ui";
import { IconFileCopy } from "@humansignal/icons";
import { DescriptionList } from "../../../components/DescriptionList/DescriptionList";
import { Oneof } from "../../../components/Oneof/Oneof";
import { getLastTraceback } from "../../../utils/helpers";
import { useCopyText } from "@humansignal/core";
import { useSettingsCopy } from "../settingsCopy";

const ZH_STATUS = {
  initialized: "已初始化",
  queued: "排队中",
  in_progress: "同步中",
  failed: "失败",
  completed_with_errors: "已完成（有错误）",
  completed: "已完成",
};

// Component to handle copy functionality within the modal
const CopyButton = ({ msg }) => {
  const copy = useSettingsCopy();
  const [copyText, copied] = useCopyText({ defaultText: msg });

  return (
    <Button variant="neutral" icon={<IconFileCopy />} onClick={() => copyText()} disabled={copied} className="w-[7rem]">
      {copied ? copy("Copied!", "已复制！") : copy("Copy", "复制")}
    </Button>
  );
};

// FIT-3893: lead with the plain-language reason the backend stores in storage.meta.error_message; the raw log stays
// one click away for support and admins.
const SyncErrorBody = ({ message, log, codeClassName }) => {
  const copy = useSettingsCopy();
  const [showDetails, setShowDetails] = useState(false);
  if (!message) return <CodeBlock code={log} variant="negative" className={codeClassName} />;
  return (
    <div className="flex flex-col gap-base">
      <Typography data-testid="storage-sync-error-message">{message}</Typography>
      <div>
        <Button size="small" look="outlined" aria-expanded={showDetails} onClick={() => setShowDetails((v) => !v)}>
          {showDetails
            ? copy("Hide technical details", "隐藏技术细节")
            : copy("Show technical details", "显示技术细节")}
        </Button>
      </div>
      {showDetails && <CodeBlock code={log} variant="negative" className={codeClassName} />}
    </div>
  );
};

export const StorageSummary = ({ target, storage, className, storageTypes = [] }) => {
  const copy = useSettingsCopy();
  const status = storage.status.replace(/_/g, " ").replace(/(^\w)/, (match) => match.toUpperCase());
  const storageStatus = copy(status, ZH_STATUS[storage.status] ?? status);
  const hasSyncErrors = storage.status === "failed" || storage.status === "completed_with_errors";
  const last_sync_count = storage.last_sync_count ? storage.last_sync_count : 0;

  const tasks_existed =
    typeof storage.meta?.tasks_existed !== "undefined" && storage.meta?.tasks_existed !== null
      ? storage.meta.tasks_existed
      : 0;
  const total_annotations =
    typeof storage.meta?.total_annotations !== "undefined" && storage.meta?.total_annotations !== null
      ? storage.meta.total_annotations
      : 0;

  // help text for tasks and annotations
  const tasks_added_help = `${last_sync_count} new tasks added during the last sync.`;
  const tasks_total_help = [
    `${tasks_existed} tasks that have been found and already synced will not be added to the project again.`,
    `${tasks_existed + last_sync_count} tasks have been added in total for this storage.`,
  ].join("\n");
  const annotations_help = `${last_sync_count} annotations successfully saved during the last sync.`;
  const total_annotations_help =
    typeof storage.meta?.total_annotations !== "undefined"
      ? `${storage.meta.total_annotations} total annotations seen in the project at the sync moment.`
      : "";

  const [errorLog, setErrorLog] = useState(null);

  const handleButtonClick = () => {
    const msg =
      `Error logs for ${target === "export" ? "export " : ""}${storage.type} ` +
      `storage ${storage.id} in project ${storage.project} and job ${storage.last_sync_job}:\n\n` +
      `${getLastTraceback(storage.traceback)}\n\n` +
      `meta = ${JSON.stringify(storage.meta)}\n`;

    setErrorLog(msg);
  };

  return (
    <div className={className}>
      <DescriptionList>
        <DescriptionList.Item term={copy("Type", "类型")}>
          {(storageTypes ?? []).find((s) => s.name === storage.type)?.title ?? storage.type}
        </DescriptionList.Item>

        <Oneof value={storage.type}>
          <SummaryS3 case={["s3", "s3s"]} storage={storage} />
          <GSCStorage case="gcs" storage={storage} />
          <AzureStorage case="azure" storage={storage} />
          <RedisStorage case="redis" storage={storage} />
          <LocalStorage case="localfiles" storage={storage} />
        </Oneof>

        <DescriptionList.Item
          term={copy("Status", "状态")}
          help={[
            "Initialized: storage was added, but never synced; sufficient for starting URI link resolving",
            "Queued: sync job is in the queue, but not yet started",
            "In progress: sync job is running",
            "Failed: sync job stopped, some errors occurred",
            "Completed with errors: sync job completed but some tasks had validation errors",
            "Completed: sync job completed successfully",
          ].join("\n")}
        >
          {hasSyncErrors ? (
            <span
              className="cursor-pointer border-b border-dashed border-negative-border-subtle text-negative-content"
              onClick={handleButtonClick}
            >
              {storageStatus}
              {copy(" (View Logs)", "（查看日志）")}
            </span>
          ) : (
            storageStatus
          )}
        </DescriptionList.Item>

        {target === "export" ? (
          <DescriptionList.Item
            term={copy("Annotations", "标注")}
            help={`${annotations_help}\n${total_annotations_help}`}
          >
            <Tooltip title={annotations_help}>
              <span>{last_sync_count}</span>
            </Tooltip>
            <Tooltip title={total_annotations_help}>
              <span>{copy(` (${total_annotations} total)`, `（共 ${total_annotations} 条）`)}</span>
            </Tooltip>
          </DescriptionList.Item>
        ) : (
          <DescriptionList.Item term={copy("Tasks", "任务")} help={`${tasks_added_help}\n${tasks_total_help}`}>
            <Tooltip title={`${tasks_added_help}\n${tasks_total_help}`} style={{ whiteSpace: "pre-wrap" }}>
              <span>{last_sync_count + tasks_existed}</span>
            </Tooltip>
            <Tooltip title={tasks_added_help}>
              <span>{copy(` (${last_sync_count} new)`, `（新增 ${last_sync_count} 个）`)}</span>
            </Tooltip>
          </DescriptionList.Item>
        )}

        <DescriptionList.Item term={copy("Last Sync", "最近同步")}>
          {storage.last_sync
            ? format(new Date(storage.last_sync), copy("MMMM dd, yyyy ∙ HH:mm:ss", "yyyy年M月d日 ∙ HH:mm:ss"))
            : copy("Not synced yet", "尚未同步")}
        </DescriptionList.Item>
      </DescriptionList>
      <ModalWindow
        open={errorLog !== null}
        onOpenChange={(open) => !open && setErrorLog(null)}
        title={copy("Storage Sync Error Log", "存储同步错误日志")}
        size="medium"
        dataTestId="storage-sync-error-log-modal"
        footer={
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", width: "100%" }}>
            {!window.APP_SETTINGS?.whitelabel_is_active && (
              <div>
                <a
                  href="https://labelstud.io/guide/storage.html#Troubleshooting"
                  target="_blank"
                  rel="noreferrer noopener"
                  aria-label={copy("Learn more about cloud storage troubleshooting", "了解如何排查云存储问题")}
                >
                  {copy("See docs", "查看文档")}
                </a>
                {copy(" for troubleshooting tips on cloud storage connections.", "了解如何排查云存储连接问题。")}
              </div>
            )}
            <Space>
              <CopyButton msg={errorLog ?? ""} />
              <Button variant="primary" className="w-[7rem]" onClick={() => setErrorLog(null)}>
                {copy("Close", "关闭")}
              </Button>
            </Space>
          </div>
        }
      >
        <SyncErrorBody
          message={storage.meta?.error_message}
          log={errorLog ?? ""}
          codeClassName="max-h-[50vh] overflow-y-auto"
        />
      </ModalWindow>
    </div>
  );
};

const SummaryS3 = ({ storage }) => {
  return <DescriptionList.Item term="Bucket">{storage.bucket}</DescriptionList.Item>;
};

const GSCStorage = ({ storage }) => {
  return <DescriptionList.Item term="Bucket">{storage.bucket}</DescriptionList.Item>;
};

const AzureStorage = ({ storage }) => {
  return <DescriptionList.Item term="Container">{storage.container}</DescriptionList.Item>;
};

const RedisStorage = ({ storage }) => {
  return (
    <>
      <DescriptionList.Item term="Path">{storage.path}</DescriptionList.Item>
      <DescriptionList.Item term="Host">
        {storage.host}
        {storage.port ? `:${storage.port}` : ""}
      </DescriptionList.Item>
    </>
  );
};

const LocalStorage = ({ storage }) => {
  return <DescriptionList.Item term="Path">{storage.path}</DescriptionList.Item>;
};
