import { formatDistanceToNow } from "date-fns";
import { FileIcon, MagnifyingGlassIcon } from "@humansignal/icons";
import { Button, EmptyState, Select, Tooltip, Typography } from "@humansignal/ui";
import { FormControl, FormInput, FormSection, FormToggle, useFormValue, formStack } from "../../../forms";
import { type StorageFile, type StorageForm, isStorageScanTimeout } from "../values";
import { useStorageCopy } from "../storageCopy";
import { zhCN } from "date-fns/locale";

interface PreviewStepProps {
  form: StorageForm;
  /** The provider's name: Redis names its location a path, local files have their own path field. */
  type: string;
  filesPreview: StorageFile[] | null;
  formatSize: (bytes: number) => string;
}

const regexFilters = [
  { title: "Images", titleZh: "图片", regex: ".*.(jpe?g|png|gif)$", blob: true },
  { title: "Videos", titleZh: "视频", regex: ".*\\.(mp4|avi|mov|wmv|webm)$", blob: true },
  { title: "Audio", titleZh: "音频", regex: ".*\\.(mp3|wav|ogg|flac)$", blob: true },
  { title: "Tabular", titleZh: "表格", regex: ".*\\.(csv|tsv)$", blob: true },
  { title: "JSON", titleZh: "JSON", regex: ".*\\.json$", blob: false },
  { title: "JSONL", titleZh: "JSONL", regex: ".*\\.jsonl$", blob: false },
  { title: "Parquet", titleZh: "Parquet", regex: ".*\\.parquet$", blob: false },
  { title: "All Tasks Files", titleZh: "全部任务文件", regex: ".*\\.(json|jsonl|parquet)$", blob: false },
] as const;

const importMethods = [
  { value: "Files", label: "Files - Automatically creates a task for each storage object (e.g. JPG, MP3, TXT)" },
  { value: "Tasks", label: "Tasks - Treat each JSON, JSONL, or Parquet as one or more task definitions per file" },
];

const shortKey = (key: string) => (key.length > 28 ? `${key.slice(0, 12)}...${key.slice(-13)}` : key);

const FilesPreview = ({
  files,
  formatSize,
}: Pick<PreviewStepProps, "formatSize"> & { files: StorageFile[] | null }) => {
  const copy = useStorageCopy();
  if (files === null) {
    return (
      <EmptyState
        className="h-full p-base"
        size="small"
        variant="neutral"
        icon={<FileIcon />}
        title={copy("No Preview Available", "暂无预览")}
        description={copy(
          'Configure your import settings and click "Load Preview" to see a sample of files that will be imported.',
          "完成导入设置后，点击「加载预览」查看将导入的文件示例。",
        )}
      />
    );
  }
  if (files.length === 0) {
    return (
      <EmptyState
        className="h-full p-base"
        size="small"
        variant="neutral"
        icon={<MagnifyingGlassIcon />}
        title={copy("No Files Found", "未找到文件")}
        description={copy(
          "No files matching your current criteria were found. Try adjusting your filter settings and reload the preview.",
          "未找到符合当前条件的文件。请调整筛选条件后重新加载预览。",
        )}
      />
    );
  }
  return (
    <div className="flex h-full flex-col gap-tighter overflow-auto p-tight" data-testid="storage-files-preview">
      {files.map((file, index) => (
        <div
          key={file.key ?? `more-${index}`}
          className="flex justify-between gap-base rounded-small bg-neutral-surface px-tight py-tightest"
        >
          {file.key === null || isStorageScanTimeout(file) ? (
            <Typography variant="body" size="smaller" fontStyle="italic">
              {file.key === null
                ? copy("... preview limit reached ...", "… 已达到预览上限 …")
                : copy("Storage scan timed out. Showing partial results.", "存储扫描超时，仅显示部分结果")}
            </Typography>
          ) : (
            <Tooltip title={file.key}>
              <Typography variant="body" size="smaller" className="min-w-0 truncate">
                {shortKey(file.key)}
              </Typography>
            </Tooltip>
          )}
          <Typography variant="body" size="smaller" className="shrink-0 whitespace-nowrap text-neutral-content-subtler">
            {[
              file.last_modified &&
                formatDistanceToNow(new Date(file.last_modified), { addSuffix: true, locale: copy(undefined, zhCN) }),
              file.size && formatSize(file.size),
            ]
              .filter(Boolean)
              .join(" • ")}
          </Typography>
        </div>
      ))}
    </div>
  );
};

export const PreviewStep = ({ form, type, filesPreview, formatSize }: PreviewStepProps) => {
  const copy = useStorageCopy();
  const importsFiles = Boolean(useFormValue(form, "use_blob_urls"));
  const isRedis = type === "redis";

  return (
    <div className={formStack}>
      <div className="grid grid-cols-1 gap-wide md:grid-cols-2">
        <FormSection title={copy("Import Configuration", "导入配置")}>
          {/* Local files has its own path field in the connection step. */}
          {type !== "localfiles" && (
            <FormInput
              form={form}
              name={isRedis ? "path" : "prefix"}
              label={isRedis ? copy("Path to Files", "文件路径") : copy("Bucket Prefix", "存储桶前缀")}
              description={
                isRedis
                  ? copy(
                      "Specify the folder path within your storage where your files are located",
                      "指定文件在存储中的文件夹路径",
                    )
                  : copy(
                      "Specify the folder path within your bucket where your files are located",
                      "指定文件在存储桶中的文件夹路径",
                    )
              }
              placeholder={copy("path/to/files/ or leave empty for root", "path/to/files/，留空表示根目录")}
            />
          )}

          <FormControl
            form={form}
            name="use_blob_urls"
            label={copy("Import Method", "导入方式")}
            description={copy("Choose how to interpret your data from storage", "选择如何解析存储中的数据")}
          >
            {(field) => (
              <Select
                name={field.name}
                triggerProps={{ id: field.id, "aria-describedby": field["aria-describedby"] }}
                value={field.value ? "Files" : "Tasks"}
                onChange={(method: string) => {
                  field.onChange(method === "Files");
                  // A filter written for one method does not fit the other.
                  form.setValue("regex_filter", "");
                }}
                onBlur={field.onBlur}
                options={importMethods.map(({ value, label }) => ({
                  value,
                  label: copy(
                    label,
                    value === "Files"
                      ? "文件：为每个存储对象创建一个任务（如 JPG、MP3、TXT）"
                      : "任务：将每个 JSON、JSONL 或 Parquet 文件解析为一个或多个任务",
                  ),
                }))}
                placeholder={copy("Select import method", "选择导入方式")}
                disabled={field.disabled}
                invalid={field.invalid}
              />
            )}
          </FormControl>

          <FormInput
            form={form}
            name="regex_filter"
            label={copy("File Name Filter", "文件名筛选")}
            description={copy(
              "Use regex patterns to filter which files are imported",
              "使用正则表达式筛选要导入的文件",
            )}
            placeholder={
              importsFiles
                ? copy(".*\\.(jpg|png)$ - imports only JPG, PNG files", ".*\\.(jpg|png)$（仅导入 JPG、PNG 文件）")
                : copy(
                    ".*\\.(json|jsonl|parquet)$ - imports task definitions",
                    ".*\\.(json|jsonl|parquet)$（导入任务定义）",
                  )
            }
          />
          <div className="flex flex-wrap items-center gap-tighter">
            <Typography variant="body" size="smaller" className="text-neutral-content-subtler">
              {copy("Common filters:", "常用筛选条件：")}
            </Typography>
            {regexFilters
              .filter((filter) => filter.blob === importsFiles)
              .map((filter) => (
                <Button
                  key={filter.regex}
                  type="button"
                  look="ghost"
                  size="smaller"
                  onClick={() => form.setValue("regex_filter", filter.regex)}
                >
                  {copy(filter.title, filter.titleZh)}
                </Button>
              ))}
          </div>

          <FormToggle
            form={form}
            name="recursive_scan"
            label={copy("Scan all sub-folders", "扫描所有子文件夹")}
            description={copy("Include files from all nested folders", "包含所有嵌套文件夹中的文件")}
          />
        </FormSection>

        <FormSection title={copy("Files Preview", "文件预览")}>
          <div className="h-[340px] overflow-hidden rounded-small border border-neutral-border">
            <FilesPreview files={filesPreview} formatSize={formatSize} />
          </div>
        </FormSection>
      </div>
    </div>
  );
};
