import { useEffect, useState } from "react";
import { useHistory } from "react-router";
import { z } from "zod";
import { Badge, Button, CodeBlock, Message, ModalWindow, Radio, Typography } from "@humansignal/ui";
import { ArrowSquareOutIcon, BookOpenIcon, CodeIcon, TerminalIcon } from "@humansignal/icons";
import { Form, FormMessage, FormRadioGroup, useAppForm, useFormValue } from "@humansignal/app-common/forms";
import { useAPI } from "../../providers/ApiProvider";
import { useFixedLocation, useParams } from "../../providers/RoutesProvider";
import { isDefined } from "../../utils/helpers";
import { useImportExportI18n } from "../importExportI18n";

// Community Edition exports run synchronously in a single HTTP request.
// Large exports can exceed typical proxy timeouts, so we warn early and link to alternatives.
const LARGE_EXPORT_TASK_THRESHOLD = 1000;
const EXPORT_TIMEOUT_DOCS_URL = "https://labelstud.io/guide/export.html#Export-timeout-in-Community-Edition";
const EXPORT_CONSOLE_DOCS_URL = "https://labelstud.io/guide/export.html#Export-using-console-command";
const EXPORT_SNAPSHOT_SDK_URL = "https://api.labelstud.io/api-reference/api-reference/projects/exports/create";
const EXPORT_FORM_ID = "export-form";

type ExportFormat = { name: string; title: string; description?: string; disabled?: boolean; tags?: string[] };

const schema = z.object({ exportType: z.string() });

const downloadFile = (blob: Blob, filename: string | null) => {
  const link = document.createElement("a");

  link.href = URL.createObjectURL(blob);
  link.download = filename ?? "";
  link.click();
};

const isTimeoutLikeStatus = (status: number) => status === 408 || status === 502 || status === 504;

/** A format's tag as a badge: Enterprise, Beta and New each get their own colour. */
const tagVariant = (tag: string) => {
  const tagLower = tag?.toLowerCase() || "";
  if (tagLower.includes("enterprise")) return "gradient";
  if (tagLower === "beta") return "plum";
  if (tagLower.includes("new")) return "positive";
  return "primary";
};

const ExternalLink = ({ href, children }: { href: string; children: React.ReactNode }) => (
  <a href={href} target="_blank" rel="noreferrer" className="inline-flex items-center gap-tightest">
    {children}
    <ArrowSquareOutIcon size={14} weight="bold" />
  </a>
);

export const ExportPage = () => {
  const { t, formatTitle, formatDescription, formatTag } = useImportExportI18n();
  const history = useHistory();
  const location = useFixedLocation();
  const pageParams = useParams();
  const api = useAPI();

  const [downloadingMessage, setDownloadingMessage] = useState(false);
  const [availableFormats, setAvailableFormats] = useState<ExportFormat[]>([]);
  const [projectCounts, setProjectCounts] = useState<{
    task_count?: number;
    annotation_count?: number;
  } | null>(null);
  const emptyExportReason =
    projectCounts?.task_count === 0
      ? t("native_export.no_tasks")
      : projectCounts?.annotation_count === 0
        ? t("native_export.no_results")
        : null;
  const [exportIssue, setExportIssue] = useState<"timeout" | null>(null);

  const form = useAppForm({
    schema,
    defaultValues: { exportType: "JSON" },
    // The export is a download: the file comes back as the response, so the request is made here.
    onSubmit: async ({ exportType }) => {
      if (emptyExportReason) return null;
      setExportIssue(null);
      const messageTimer = window.setTimeout(() => setDownloadingMessage(true), 1000);

      try {
        const response = await api.callApi<any>("exportRaw", {
          params: { pk: pageParams.id, exportType },
        });

        // The API proxy can return `null` for certain network errors; treat it as timeout-like
        // and show actionable guidance instead of a generic error.
        if (!response) {
          setExportIssue("timeout");
          return null;
        }

        if (response.ok) {
          const blob = await response.blob();

          downloadFile(blob, response.headers.get("filename"));
          return { $meta: { ok: true, status: response.status } };
        }

        if (isTimeoutLikeStatus(response.status)) {
          setExportIssue("timeout");
          return null;
        }

        api.handleError(response);
        return null;
      } finally {
        window.clearTimeout(messageTimer);
        setDownloadingMessage(false);
      }
    },
  });
  const exportType = useFormValue(form, "exportType");
  const downloading = form.isSubmitting;

  useEffect(() => {
    if (isDefined(pageParams.id)) {
      let cancelled = false;

      api
        .callApi<ExportFormat[]>("exportFormats", {
          params: {
            pk: pageParams.id,
          },
        })
        .then((formats) => {
          if (cancelled || !formats) return;
          setAvailableFormats(formats);
          if (formats[0]?.name) form.setValue("exportType", formats[0].name);
        });

      // Fetch project metadata to show a proactive warning for large exports.
      // This is best-effort and should not trigger global error UI if it fails.
      api
        .callApi<NonNullable<typeof projectCounts>>("dataManagerProject", {
          params: { project: pageParams.id },
          errorFilter: () => true,
        })
        .then((project) => {
          if (cancelled) return;
          setProjectCounts(project ?? null);
        });

      return () => {
        cancelled = true;
      };
    }
  }, [pageParams.id]);

  return (
    <ModalWindow
      open
      onOpenChange={(open) => {
        if (open || downloading) return;
        const path = location.pathname.replace(ExportPage.path, "");
        const search = location.search;

        history.replace(`${path}${search !== "?" ? search : ""}`);
      }}
      title={t("native_export.title")}
      size="medium"
      showCloseButton={!downloading}
      closeOnScrimClick={false}
      dataTestId="export-modal"
      footer={
        <div className="flex flex-wrap items-center justify-between gap-base">
          <Typography variant="body" size="small" className="min-w-[240px] flex-1">
            <a href={EXPORT_TIMEOUT_DOCS_URL} target="_blank" rel="noreferrer">
              {t("native_export.help")}
            </a>
          </Typography>
          <Button
            type="submit"
            form={EXPORT_FORM_ID}
            className="w-[135px]"
            waiting={downloading}
            disabled={!!emptyExportReason || availableFormats.length === 0}
            aria-describedby={emptyExportReason ? "export-empty-reason" : undefined}
            aria-label={t("native_export.title")}
          >
            {t("native_export.submit")}
          </Button>
        </div>
      }
    >
      <Form form={form} id={EXPORT_FORM_ID}>
        <FormRadioGroup form={form} name="exportType" label={t("native_export.choose")} variant="card">
          {availableFormats.map((format) => {
            const description = formatDescription(format.name, format.description);

            return (
              <Radio
                key={format.name}
                value={format.name}
                disabled={format.disabled}
                label={formatTitle(format.name, format.title)}
                description={
                  format.tags?.length ? (
                    <span className="flex flex-col gap-tight">
                      <span className="flex flex-wrap items-center gap-tighter">
                        {format.tags.map((tag) => (
                          <Badge key={tag} variant={tagVariant(tag)} size="small">
                            {formatTag(tag)}
                          </Badge>
                        ))}
                      </span>
                      {description && <span>{description}</span>}
                    </span>
                  ) : (
                    description
                  )
                }
              />
            );
          })}
        </FormRadioGroup>
        <Typography variant="body" size="small" className="text-neutral-content-subtler">
          {t("native_export.request_intro")}
          <a href="https://github.com/HumanSignal/label-studio-converter/issues" target="_blank" rel="noreferrer">
            {t("native_export.converter")}
          </a>
          {t("native_export.request_end")}
        </Typography>
        <ExportLargeProjectWarning taskCount={projectCounts?.task_count ?? null} />
        {emptyExportReason && <p id="export-empty-reason">{emptyExportReason}</p>}
        {exportIssue === "timeout" && <ExportTimeoutGuidance projectId={pageParams.id} exportType={exportType} />}
        {downloadingMessage && (
          <Typography variant="body" size="small" className="text-center text-neutral-content-subtle">
            {t("native_export.preparing")}
          </Typography>
        )}
        <FormMessage />
      </Form>
    </ModalWindow>
  );
};

ExportPage.path = "/export";
ExportPage.modal = true;

const ExportLargeProjectWarning = ({ taskCount }: { taskCount: number | null }) => {
  const { t, locale } = useImportExportI18n();
  if (taskCount === null || !Number.isFinite(taskCount) || taskCount < LARGE_EXPORT_TASK_THRESHOLD) return null;

  return (
    <Message
      variant="primary"
      size="small"
      title={t("native_export.large_project", { count: taskCount.toLocaleString(locale) })}
    >
      {t("native_export.large_tip")}
      <a href={EXPORT_TIMEOUT_DOCS_URL} target="_blank" rel="noreferrer">
        {t("native_export.cli_sdk")}
      </a>
      {t("native_export.period")}
    </Message>
  );
};

const GuidanceItem = ({ icon, children }: { icon: React.ReactNode; children: React.ReactNode }) => (
  <div className="flex items-start gap-tight">
    <span className="mt-tightest flex shrink-0 text-neutral-icon">{icon}</span>
    <div className="flex min-w-0 flex-1 flex-col gap-tight">{children}</div>
  </div>
);

const ExportTimeoutGuidance = ({ projectId, exportType }: { projectId: string | number; exportType: string }) => {
  const { t } = useImportExportI18n();
  const cliCommand = `label-studio export ${projectId} ${exportType} --export-path=<output-path>`;

  return (
    <Message variant="warning" size="small" title={t("native_export.timed_out")}>
      <div className="flex flex-col gap-base">
        <Typography variant="body" size="small">
          {t("native_export.sync_tip")}
        </Typography>
        <Typography variant="label" size="small">
          {t("native_export.recommended")}
        </Typography>
        <GuidanceItem icon={<TerminalIcon size={16} weight="bold" />}>
          <Typography variant="body" size="small">
            {t("native_export.console_intro")}
            <ExternalLink href={EXPORT_CONSOLE_DOCS_URL}>{t("native_export.console")}</ExternalLink>
            {t("native_export.console_end")}
          </Typography>
          <CodeBlock code={cliCommand} allowCopy />
        </GuidanceItem>
        <GuidanceItem icon={<CodeIcon size={16} weight="bold" />}>
          <Typography variant="body" size="small">
            {t("native_export.sdk_intro")}
            <ExternalLink href={EXPORT_SNAPSHOT_SDK_URL}>{t("native_export.sdk")}</ExternalLink>
            {t("native_export.sdk_end")}
          </Typography>
        </GuidanceItem>
        <GuidanceItem icon={<BookOpenIcon size={16} weight="bold" />}>
          <Typography variant="body" size="small">
            {t("native_export.details")}
            <ExternalLink href={EXPORT_TIMEOUT_DOCS_URL}>{t("native_export.timeout_docs")}</ExternalLink>
          </Typography>
        </GuidanceItem>
      </div>
    </Message>
  );
};
