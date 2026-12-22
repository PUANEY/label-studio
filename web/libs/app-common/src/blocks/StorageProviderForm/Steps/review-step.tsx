import { Message, Typography } from "@humansignal/ui";
import { useFormValues, formStack } from "../../../forms";
import type { ProviderConfig } from "../types/common";
import { type StorageFile, type StorageForm, isStorageScanTimeout } from "../values";
import { useStorageCopy } from "../storageCopy";

interface ReviewStepProps {
  form: StorageForm;
  config?: ProviderConfig;
  filesPreview?: StorageFile[] | null;
  formatSize: (bytes: number) => string;
}

const Detail = ({ label, value }: { label: string; value: string }) => (
  <div className="flex min-w-0 flex-col gap-tightest">
    <Typography variant="body" size="small" className="text-neutral-content-subtler">
      {label}
    </Typography>
    <Typography variant="label" size="medium">
      {value}
    </Typography>
  </div>
);

const summarize = (
  files: StorageFile[],
  formatSize: (bytes: number) => string,
  copy: ReturnType<typeof useStorageCopy>,
) => {
  const scanTimedOut = files.some(isStorageScanTimeout);
  const hasMore = files.some((file) => file.key === null);
  const listed = files.filter((file) => file.key !== null && !isStorageScanTimeout(file));
  const bytes = listed.reduce((sum, file) => sum + (file.size || 0), 0);
  if (scanTimedOut) {
    return {
      count: copy(`${listed.length} files scanned`, `已扫描到 ${listed.length} 个文件`),
      size: formatSize(bytes),
      sizeLabel: copy("Scanned file size", "已扫描文件大小"),
    };
  }
  return {
    count: hasMore
      ? copy(`More than ${listed.length} files`, `超过 ${listed.length} 个文件`)
      : copy(`${listed.length} files`, `${listed.length} 个文件`),
    size: hasMore ? copy(`More than ${formatSize(bytes)}`, `超过 ${formatSize(bytes)}`) : formatSize(bytes),
    sizeLabel: copy("Total size", "总大小"),
  };
};

export const ReviewStep = ({ form, config, filesPreview, formatSize }: ReviewStepProps) => {
  const copy = useStorageCopy();
  const values = useFormValues(form);
  const summary = filesPreview ? summarize(filesPreview, formatSize, copy) : null;

  return (
    <div className={formStack}>
      <div className="grid grid-cols-2 gap-base">
        <Detail label={copy("Provider", "存储服务商")} value={config?.title ?? values.provider} />
        <Detail
          label={copy("Storage Location", "存储位置")}
          value={values.bucket || values.container || copy("Not specified", "未指定")}
        />
        {values.prefix && <Detail label={copy("Prefix", "前缀")} value={values.prefix} />}
        {summary && (
          <>
            <Detail label={copy("Files to import", "待导入文件")} value={summary.count} />
            <Detail label={summary.sizeLabel} value={summary.size} />
          </>
        )}
      </div>

      <Message variant="primary" title={copy("Import Process", "导入过程")}>
        {copy(
          "Files will be imported in the background. You can continue working while the import is in progress.",
          "文件将在后台导入，导入期间可以继续工作。",
        )}
      </Message>
    </div>
  );
};
