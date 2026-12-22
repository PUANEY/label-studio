/**
 * 两步式新建项目（对照截图 03）：
 * 第 1 步 基本信息 + 智能预标注配置（M1 只能保存关闭态）；第 2 步 模板/标注配置预览与最终提交。
 *
 * - 不预建草稿项目，最后提交才创建；导入在进入数据管理后进行。
 * - 异常不丢输入：表单状态写入 sessionStorage，提交失败留在当前步骤。
 * - 未保存离开需要确认。
 */

import { useUpdatePageTitle } from "@humansignal/core";
import { useEffect, useMemo, useRef, useState } from "react";
import { useHistory } from "react-router-dom";
import {
  Button,
  Card,
  ConfirmDialog,
  Input,
  NumberInput,
  Radio,
  RadioGroup,
  Select,
  TextArea,
  Toggle,
  Typography,
  useToast,
  ToastType,
} from "@humansignal/ui";
import { ArrowLeftIcon } from "@phosphor-icons/react";
import { MzsApiError } from "../../api/client";
import { useCreateProject, useModels, usePermissions } from "../../api/hooks";
import { useErrorMessage } from "../../components/StateViews";
import { useI18n, type I18nKey } from "../../i18n";
import type { PrelabelTrigger } from "../../types";
import { parseLabels, PROJECT_TEMPLATES, validateLabelConfig } from "./templates";

const DRAFT_KEY = "mzs.create-project.draft";

interface Draft {
  title: string;
  description: string;
  templateId: string;
  labelConfig: string;
  trigger: PrelabelTrigger;
  displayThreshold: number;
  acceptThreshold: number;
}

const defaultDraft = (): Draft => ({
  title: "",
  description: "",
  templateId: PROJECT_TEMPLATES[0].id,
  labelConfig: PROJECT_TEMPLATES[0].config,
  trigger: "manual",
  displayThreshold: 0.35,
  acceptThreshold: 0.9,
});

const readDraft = (): Draft => {
  try {
    const raw = window.sessionStorage.getItem(DRAFT_KEY);
    if (!raw) return defaultDraft();
    return { ...defaultDraft(), ...(JSON.parse(raw) as Partial<Draft>) };
  } catch {
    return defaultDraft();
  }
};

const TRIGGERS: PrelabelTrigger[] = ["import_sync", "manual", "on_open"];

export const CreateProjectPage = () => {
  const { t } = useI18n();
  useUpdatePageTitle(t("create.title"));
  const history = useHistory();
  const toast = useToast();
  const errorMessage = useErrorMessage();
  const { has } = usePermissions();
  const createProject = useCreateProject();
  const modelsQuery = useModels({ page_size: 100 }, { enabled: has("models.view") });

  const [step, setStep] = useState<1 | 2>(1);
  const [draft, setDraft] = useState<Draft>(readDraft);
  const [titleError, setTitleError] = useState<string | null>(null);
  const [configError, setConfigError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [discardOpen, setDiscardOpen] = useState(false);
  const [retryNote, setRetryNote] = useState<string | null>(null);
  /**
   * 幂等键跟随「提交内容」：内容不变就复用同一个键，
   * 只有内容变更、明确成功或被服务端明确拒绝时才换新键（评审 P0-3）。
   */
  const submission = useRef<{ key: string; signature: string } | null>(null);

  const dirty = draft.title.trim() !== "" || draft.description.trim() !== "";

  useEffect(() => {
    try {
      window.sessionStorage.setItem(DRAFT_KEY, JSON.stringify(draft));
    } catch {
      /* ignore */
    }
  }, [draft]);

  useEffect(() => {
    if (!dirty) return;
    const handler = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [dirty]);

  const labels = useMemo(() => parseLabels(draft.labelConfig), [draft.labelConfig]);
  const models = modelsQuery.data?.results ?? [];

  const leave = () => {
    try {
      window.sessionStorage.removeItem(DRAFT_KEY);
    } catch {
      /* ignore */
    }
    history.push("/projects");
  };

  const goBack = () => {
    if (dirty) setDiscardOpen(true);
    else leave();
  };

  const goNext = () => {
    if (!draft.title.trim()) {
      setTitleError(t("create.error.titleRequired"));
      return;
    }
    setTitleError(null);
    setStep(2);
  };

  const validate = () => {
    const reason = validateLabelConfig(draft.labelConfig);
    setConfigError(reason ? t("settings.config.invalid", { reason }) : null);
    return reason === null;
  };

  const submit = async () => {
    if (!draft.title.trim()) {
      setTitleError(t("create.error.titleRequired"));
      setStep(1);
      return;
    }
    if (!draft.labelConfig.trim()) {
      setConfigError(t("create.error.configRequired"));
      return;
    }

    setSubmitError(null);

    const input = {
      title: draft.title.trim(),
      description: draft.description.trim(),
      label_config: draft.labelConfig,
      // M1 只能保存关闭态；开启由服务端以 PRELABEL_UNAVAILABLE 拒绝。
      prelabel: {
        enabled: false,
        trigger: draft.trigger,
        display_threshold: draft.displayThreshold,
        auto_accept: false,
        accept_threshold: draft.acceptThreshold,
      },
    };
    const signature = JSON.stringify(input);
    if (!submission.current || submission.current.signature !== signature) {
      submission.current = { key: crypto.randomUUID(), signature };
    }

    try {
      const result = await createProject.mutateAsync({ input, idempotencyKey: submission.current.key });
      try {
        window.sessionStorage.removeItem(DRAFT_KEY);
      } catch {
        /* ignore */
      }
      // 明确成功：下一次提交是新的操作，换新键。
      submission.current = null;
      setRetryNote(null);
      toast?.show({ message: t("create.created", { name: result.project.title }), type: ToastType.info });
      history.push(`/projects/${result.project.id}/data`);
    } catch (error) {
      // 失败留在当前步骤，输入保持不变。
      setSubmitError(errorMessage(error));
      const status = error instanceof MzsApiError ? error.status : 0;
      const definitelyRejected = status >= 400 && status < 500 && status !== 408 && status !== 429;
      if (definitelyRejected) {
        // 服务端明确拒绝、没有创建任何东西：换新键。
        submission.current = null;
        setRetryNote(null);
      } else {
        // 结果未知（超时/网络/5xx）：保留同一个键，重试不会重复创建。
        setRetryNote(t("create.retrySafe"));
      }
    }
  };

  return (
    <div
      className="mzs-create-project-page mx-auto w-full flex flex-col gap-wide p-wide max-w-[1240px]"
      data-testid="mzs-create-project"
    >
      <div className="flex items-center gap-tight">
        <Button
          look="ghost"
          variant="neutral"
          size="small"
          aria-label={t("common.back")}
          onClick={goBack}
          leading={<ArrowLeftIcon />}
          data-testid="mzs-create-back"
        />
        <Typography variant="headline" size="small" className="text-xl font-semibold">
          {t("create.title")}
        </Typography>
      </div>

      <ol className="flex items-center gap-tight text-sm" aria-label="steps">
        {[1, 2].map((index) => (
          <li
            key={index}
            className={`px-tight py-tightest rounded-small border ${
              step === index
                ? "border-[var(--mzs-brand)] text-[var(--mzs-nav-active-fg)] bg-[var(--mzs-nav-active-bg)]"
                : "border-neutral-border-subtle text-neutral-content-subtler"
            }`}
            aria-current={step === index ? "step" : undefined}
          >
            {index}. {t(index === 1 ? "create.step1" : "create.step2")}
          </li>
        ))}
      </ol>

      {step === 1 ? (
        <>
          <Card size="compact" title={t("create.basic")}>
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-wide">
              <label className="flex flex-col gap-tightest text-sm">
                <span>
                  {t("create.field.title")} <span className="text-negative-content">*</span>
                </span>
                <Input
                  value={draft.title}
                  invalid={!!titleError}
                  onChange={(event) => setDraft({ ...draft, title: event.target.value })}
                  data-testid="mzs-create-title"
                />
                {titleError && (
                  <span className="text-xs text-negative-content" role="alert">
                    {titleError}
                  </span>
                )}
              </label>

              <label className="flex flex-col gap-tightest text-sm">
                <span>{t("create.field.description")}</span>
                <TextArea
                  value={draft.description}
                  rows={3}
                  placeholder={t("create.field.descriptionPlaceholder")}
                  onChange={(event) => setDraft({ ...draft, description: event.target.value })}
                  data-testid="mzs-create-description"
                />
              </label>
            </div>
          </Card>

          <Card size="compact" title={t("create.prelabel.title")}>
            <div className="flex flex-col gap-wide">
              <div className="flex items-start justify-between gap-wide rounded-small border border-neutral-border-subtle p-tight">
                <div className="flex flex-col gap-tightest">
                  <span className="font-medium">{t("create.prelabel.enable")}</span>
                  <span className="text-sm text-neutral-content-subtler">{t("create.prelabel.enableHint")}</span>
                </div>
                <Toggle checked={false} disabled onChange={() => undefined} aria-label={t("create.prelabel.enable")} />
              </div>

              <label className="flex flex-col gap-tightest text-sm">
                <span>{t("create.prelabel.model")}</span>
                <Select
                  value={undefined}
                  disabled
                  placeholder={t("create.prelabel.modelPlaceholder")}
                  options={models.map((model) => ({ value: model.id, label: model.name }))}
                  onChange={() => undefined}
                  dataTestid="mzs-create-model"
                />
                <span className="text-xs text-neutral-content-subtler">{t("create.prelabel.modelHint")}</span>
              </label>

              <div className="flex flex-col gap-tightest">
                <span className="text-sm">{t("create.prelabel.trigger")}</span>
                <RadioGroup
                  name="mzs-create-trigger"
                  value={draft.trigger}
                  onValueChange={(value) => setDraft({ ...draft, trigger: value as PrelabelTrigger })}
                  disabled
                >
                  {TRIGGERS.map((trigger) => (
                    <Radio
                      key={trigger}
                      value={trigger}
                      label={t(`create.prelabel.trigger.${trigger}` as I18nKey)}
                      description={t(`create.prelabel.trigger.${trigger}.hint` as I18nKey)}
                    />
                  ))}
                </RadioGroup>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-wide">
                <label className="flex flex-col gap-tightest text-sm">
                  <span>{t("create.prelabel.display")}</span>
                  <NumberInput
                    value={draft.displayThreshold}
                    min={0}
                    max={1}
                    step={0.05}
                    precision={2}
                    disabled
                    onValueChange={(value) => setDraft({ ...draft, displayThreshold: value ?? 0 })}
                  />
                </label>
                <div className="flex items-center justify-between gap-tight rounded-small border border-neutral-border-subtle p-tight">
                  <span className="text-sm">{t("create.prelabel.autoAccept")}</span>
                  <Toggle
                    checked={false}
                    disabled
                    onChange={() => undefined}
                    aria-label={t("create.prelabel.autoAccept")}
                  />
                </div>
              </div>

              <p className="rounded-small bg-primary-background text-primary-content p-tight text-sm" role="note">
                {t("create.prelabel.m1Notice")}
              </p>
            </div>
          </Card>

          <div className="flex justify-end gap-tight">
            <Button look="outlined" variant="neutral" onClick={goBack}>
              {t("common.cancel")}
            </Button>
            <Button onClick={goNext} data-testid="mzs-create-next">
              {t("create.next")}
            </Button>
          </div>
        </>
      ) : (
        <>
          <Card size="compact" title={t("create.template")} description={t("create.template.hint")}>
            <RadioGroup
              name="mzs-create-template"
              value={draft.templateId}
              onValueChange={(value) => {
                const template = PROJECT_TEMPLATES.find((item) => item.id === value);
                setDraft({ ...draft, templateId: value, labelConfig: template?.config ?? draft.labelConfig });
              }}
              orientation="horizontal"
            >
              {PROJECT_TEMPLATES.map((template) => (
                <Radio
                  key={template.id}
                  value={template.id}
                  label={template.title_zh}
                  description={template.title_en}
                />
              ))}
            </RadioGroup>
          </Card>

          <Card size="compact" title={t("create.config")} description={t("create.config.hint")}>
            <div className="flex flex-col gap-wide">
              <TextArea
                value={draft.labelConfig}
                rows={12}
                placeholder={t("create.config.placeholder")}
                onChange={(event) => setDraft({ ...draft, labelConfig: event.target.value })}
                className="font-mono text-xs"
                data-testid="mzs-create-config"
              />

              <div className="flex flex-wrap items-center gap-tight">
                <Button
                  look="outlined"
                  variant="neutral"
                  size="small"
                  onClick={validate}
                  data-testid="mzs-create-validate"
                >
                  {t("settings.config.validate")}
                </Button>
                {configError ? (
                  <span className="text-sm text-negative-content" role="alert">
                    {configError}
                  </span>
                ) : (
                  labels.length > 0 && (
                    <span className="text-sm text-positive-content">{t("settings.config.valid")}</span>
                  )
                )}
              </div>

              <div className="flex flex-col gap-tightest">
                <span className="text-sm font-medium">{t("create.preview")}</span>
                {labels.length === 0 ? (
                  <span className="text-sm text-neutral-content-subtler">{t("create.preview.empty")}</span>
                ) : (
                  <div className="flex flex-wrap gap-tightest" data-testid="mzs-create-preview">
                    {labels.map((label) => (
                      <span
                        key={label}
                        className="rounded-small bg-neutral-surface-inset px-tight py-tightest text-xs text-neutral-content"
                      >
                        {label}
                      </span>
                    ))}
                  </div>
                )}
              </div>

              {submitError && (
                <p className="text-sm text-negative-content" role="alert" data-testid="mzs-create-error">
                  {submitError}
                </p>
              )}
              {retryNote && (
                <p className="text-sm text-neutral-content-subtler" role="note" data-testid="mzs-create-retry-note">
                  {retryNote}
                </p>
              )}
            </div>
          </Card>

          <div className="flex justify-between gap-tight">
            <Button look="outlined" variant="neutral" onClick={() => setStep(1)} data-testid="mzs-create-prev">
              {t("create.back")}
            </Button>
            <Button onClick={submit} waiting={createProject.isPending} data-testid="mzs-create-submit">
              {t("create.submit")}
            </Button>
          </div>
        </>
      )}

      <ConfirmDialog
        open={discardOpen}
        onOpenChange={setDiscardOpen}
        title={t("create.discardTitle")}
        okText={t("create.discardAction")}
        cancelText={t("create.keepEditing")}
        buttonLook="negative"
        onOk={leave}
        dataTestId="mzs-create-discard"
      >
        {t("create.discardConfirm")}
      </ConfirmDialog>
    </div>
  );
};
