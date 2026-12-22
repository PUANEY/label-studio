import { Message, Typography } from "@humansignal/ui";
import { FormSection, useFormValues, formStack } from "../../../forms";
import type { ProviderConfig } from "../types/common";
import type { StorageFile, StorageForm } from "../values";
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

/** The preview ends with a row without a key when the storage holds more files than the preview lists. */
const summarize = (
  files: StorageFile[],
  formatSize: (bytes: number) => string,
  copy: ReturnType<typeof useStorageCopy>,
) => {
  const hasMore = files[files.length - 1]?.key === null;
  const listed = hasMore ? files.slice(0, -1) : files;
  const bytes = listed.reduce((sum, file) => sum + (file.size || 0), 0);
  return {
    count: hasMore
      ? copy(`More than ${listed.length} files`, `超过 ${listed.length} 个文件`)
      : copy(`${listed.length} files`, `${listed.length} 个文件`),
    size: hasMore ? copy(`More than ${formatSize(bytes)}`, `超过 ${formatSize(bytes)}`) : formatSize(bytes),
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
            <Detail label={copy("Total size", "总大小")} value={summary.size} />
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
