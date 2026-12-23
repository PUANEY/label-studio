import { useUpdatePageTitle } from "@humansignal/core";
import { useEffect, useRef, useState } from "react";
import { useHistory } from "react-router-dom";
import { MzsApiError } from "../../api/client";
import { useCheckCompatibility, useCreateProject, useModels, useMzsMode, usePermissions } from "../../api/hooks";
import { useErrorMessage } from "../../components/StateViews";
import { PrelabelPolicySection, type PrelabelPolicyDraft } from "../../features/prelabel";
import { PROJECT_COLOR_PRESETS, ProjectColorPicker } from "../../components/ProjectColor/ProjectColorPicker";
import { pickTitle, useI18n } from "../../i18n";
import { mzsRoutes } from "../../routes";
import { navigationPriority, useNavigationGuard } from "../../routes/navigation";
import type { CreateProjectInput, PrelabelTrigger } from "../../types";
import { PageHeader, ShellOverlay, StatusTag, useMzsAntApp } from "../../ui";
import { Alert, Button, Card, Form, Input, Radio, Space, Steps } from "../../ui/antd";
import layout from "../../ui/layout.module.css";
import { parseLabels, PROJECT_TEMPLATES, validateLabelConfig } from "./templates";

const DRAFT_KEY = "mzs.create-project.draft";
const SUBMISSION_KEY = "mzs.create-project.submission";
const initialDraft = {
  title: "",
  description: "",
  color: PROJECT_COLOR_PRESETS[0].value,
  templateId: PROJECT_TEMPLATES[0].id,
  labelConfig: PROJECT_TEMPLATES[0].config,
  trigger: "manual" as PrelabelTrigger,
  displayThreshold: 0.35,
  acceptThreshold: 0.9,
  prelabelEnabled: false,
  modelId: null as number | null,
  autoAccept: false,
};

type Submission = { key: string; signature: string; input: CreateProjectInput };
const readSession = <T,>(key: string, fallback: T): T => {
  try {
    return JSON.parse(sessionStorage.getItem(key) ?? "null") ?? fallback;
  } catch {
    return fallback;
  }
};
const writeSession = (key: string, value: unknown) => {
  try {
    if (value === null) sessionStorage.removeItem(key);
    else sessionStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Storage can be unavailable without preventing a submission.
  }
};

export const CreateProjectPage = () => {
  const { t, locale } = useI18n();
  useUpdatePageTitle(t("create.title"));
  const history = useHistory();
  const { message } = useMzsAntApp();
  const errorMessage = useErrorMessage();
  const { mode } = useMzsMode();
  const { has, hasAll } = usePermissions();
  const canConfigure = mode === "real" && hasAll(["projects.create", "models.view", "models.bind", "prelabel.manage"]);
  const canAutoAccept = canConfigure && has("prelabel.auto_accept");
  const modelsQuery = useModels({ page_size: 100 }, { enabled: canConfigure });
  const prelabelUnavailable =
    mode !== "real" || (!modelsQuery.isLoading && (modelsQuery.data?.results.length ?? 0) === 0);
  const createProject = useCreateProject();
  const checkCompatibility = useCheckCompatibility();
  const submitting = createProject.isLoading || checkCompatibility.isLoading;
  const [step, setStep] = useState(0);
  const [draft, setDraft] = useState(() => ({ ...initialDraft, ...readSession(DRAFT_KEY, {}) }));
  const [titleError, setTitleError] = useState(false);
  const [validation, setValidation] = useState<{ valid: boolean; text: string } | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [retryNote, setRetryNote] = useState(false);
  const [discardOpen, setDiscardOpen] = useState(false);
  const submission = useRef<Submission | null>(readSession(SUBMISSION_KEY, null));
  const busy = useRef(false);
  const allowLeave = useRef(false);
  const resolveNavigation = useRef<(allow: boolean) => void>();
  const dirty = JSON.stringify(draft) !== JSON.stringify(initialDraft);
  const policy: PrelabelPolicyDraft = {
    enabled: !prelabelUnavailable && canConfigure && draft.prelabelEnabled,
    model_id: canConfigure ? draft.modelId : null,
    trigger: draft.trigger,
    display_threshold: draft.displayThreshold,
    accept_threshold: draft.acceptThreshold,
    auto_accept: canAutoAccept && draft.prelabelEnabled && draft.autoAccept,
  };

  useEffect(() => {
    writeSession(DRAFT_KEY, dirty ? draft : null);
  }, [draft, dirty]);
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      if (allowLeave.current) return;
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  useNavigationGuard(navigationPriority.form, () => {
    if (allowLeave.current) return;
    if (busy.current) return false;
    if (!dirty) return;
    setDiscardOpen(true);
    return new Promise<boolean>((resolve) => {
      resolveNavigation.current = resolve;
    });
  });

  const leave = () => history.push(mzsRoutes.projects());
  const clearDraft = () => {
    writeSession(DRAFT_KEY, null);
    writeSession(SUBMISSION_KEY, null);
    submission.current = null;
  };
  const resolveDiscard = (discard: boolean) => {
    if (discard) clearDraft();
    resolveNavigation.current?.(discard);
    resolveNavigation.current = undefined;
    setDiscardOpen(false);
  };
  const goNext = () => {
    if (!draft.title.trim()) {
      setTitleError(true);
      return;
    }
    setStep(1);
  };
  const validate = () => {
    const reason = validateLabelConfig(draft.labelConfig);
    setValidation(
      reason
        ? { valid: false, text: t("settings.config.invalid", { reason }) }
        : { valid: true, text: t("settings.config.valid") },
    );
    return reason === null;
  };
  const submit = async () => {
    if (busy.current) return;
    if (!draft.title.trim()) {
      setTitleError(true);
      setStep(0);
      return;
    }
    if (!validate()) return;
    setSubmitError(null);
    setRetryNote(false);
    const { model_id, ...prelabel } = policy;
    if (
      prelabel.display_threshold < 0 ||
      prelabel.accept_threshold > 1 ||
      prelabel.display_threshold > prelabel.accept_threshold
    ) {
      setSubmitError(t("error.INVALID_PARAMETER"));
      return;
    }
    if (prelabel.enabled && model_id === null) {
      setSubmitError(t("create.prelabel.modelPlaceholder"));
      return;
    }
    const input: CreateProjectInput = {
      title: draft.title.trim(),
      description: draft.description.trim(),
      color: draft.color,
      label_config: draft.labelConfig,
      prelabel,
    };
    const signature = JSON.stringify([input, prelabel.enabled ? model_id : null]);
    busy.current = true;
    try {
      if (submission.current?.signature !== signature || !submission.current.input) {
        if (prelabel.enabled && model_id !== null) {
          const compatibility = await checkCompatibility.mutateAsync({ id: model_id, labelConfig: input.label_config });
          const mode = prelabel.trigger === "on_open" ? "interactive" : "batch";
          if (!compatibility.compatible || !compatibility.capabilities.modes.includes(mode)) {
            setSubmitError(
              t("models.bindIncompatible", {
                reason: compatibility.issues[0]?.message ?? t("error.INCOMPATIBLE_CONFIG"),
              }),
            );
            return;
          }
          input.prelabel = {
            ...prelabel,
            model_id,
            label_map: compatibility.proposed_label_map,
            expected_endpoint_revision: compatibility.endpoint_revision,
          };
        }
        submission.current = { key: crypto.randomUUID(), signature, input };
        writeSession(SUBMISSION_KEY, submission.current);
      }
      const result = await createProject.mutateAsync({
        input: submission.current.input,
        idempotencyKey: submission.current.key,
      });
      clearDraft();
      allowLeave.current = true;
      message.success(t("create.created", { name: result.project.title }));
      history.push(mzsRoutes.projectData(result.project.id));
    } catch (error) {
      setSubmitError(errorMessage(error));
      if (submission.current?.signature !== signature) return;
      const status = error instanceof MzsApiError ? error.status : 0;
      const rejected = status >= 400 && status < 500 && status !== 408 && status !== 429;
      if (rejected) {
        submission.current = null;
        writeSession(SUBMISSION_KEY, null);
      }
      setRetryNote(!rejected);
    } finally {
      busy.current = false;
    }
  };

  return (
    <div className={`${layout.pageStack} mx-auto w-full max-w-[1024px]`} data-testid="mzs-create-project">
      <PageHeader
        title={t("create.title")}
        actions={
          <Button onClick={leave} disabled={submitting} data-testid="mzs-create-back">
            {t("common.back")}
          </Button>
        }
      />
      <Card>
        <Steps current={step} items={[{ title: t("create.step1") }, { title: t("create.step2") }]} />
      </Card>
      <Form
        layout="vertical"
        disabled={submitting}
        onFinish={step === 0 ? goNext : submit}
        className="flex flex-col gap-wide"
      >
        {step === 0 ? (
          <>
            <Card title={t("create.basic")}>
              <Form.Item
                label={t("create.field.title")}
                htmlFor="mzs-create-title"
                required
                validateStatus={titleError ? "error" : undefined}
                help={titleError ? t("create.error.titleRequired") : undefined}
              >
                <Input
                  id="mzs-create-title"
                  value={draft.title}
                  onChange={(event) => {
                    setDraft({ ...draft, title: event.target.value });
                    setTitleError(false);
                  }}
                  data-testid="mzs-create-title"
                />
              </Form.Item>
              <Form.Item label={t("create.field.description")} htmlFor="mzs-create-description" className="!mb-0">
                <Input.TextArea
                  id="mzs-create-description"
                  value={draft.description}
                  rows={3}
                  placeholder={t("create.field.descriptionPlaceholder")}
                  onChange={(event) => setDraft({ ...draft, description: event.target.value })}
                  data-testid="mzs-create-description"
                />
              </Form.Item>
              <Form.Item label={t("settings.general.color")} className="!mb-0">
                <ProjectColorPicker
                  value={draft.color}
                  onChange={(next) => setDraft({ ...draft, color: next })}
                  aria-label={t("settings.general.color")}
                />
              </Form.Item>
            </Card>
            <Card title={t("create.prelabel.title")}>
              <PrelabelPolicySection
                value={policy}
                onChange={(next) =>
                  setDraft({
                    ...draft,
                    prelabelEnabled: next.enabled,
                    modelId: next.model_id,
                    trigger: next.trigger,
                    displayThreshold: next.display_threshold,
                    acceptThreshold: next.accept_threshold,
                    autoAccept: next.auto_accept,
                  })
                }
                models={canConfigure ? (modelsQuery.data?.results ?? []) : []}
                loading={canConfigure && modelsQuery.isLoading}
                disabled={prelabelUnavailable || modelsQuery.isLoading || !canConfigure || submitting}
                enableBlockedReason={prelabelUnavailable ? t("create.prelabel.m1Unavailable") : undefined}
                canAutoAccept={canAutoAccept && policy.enabled}
              />
            </Card>
            <div className="flex justify-end gap-tight">
              <Button onClick={leave}>{t("common.cancel")}</Button>
              <Button type="primary" htmlType="submit" data-testid="mzs-create-next">
                {t("create.next")}
              </Button>
            </div>
          </>
        ) : (
          <>
            <Card title={t("create.template")}>
              <Radio.Group
                value={draft.templateId}
                aria-label={t("create.template")}
                onChange={(event) => {
                  const template = PROJECT_TEMPLATES.find((item) => item.id === event.target.value);
                  if (template) setDraft({ ...draft, templateId: template.id, labelConfig: template.config });
                  setValidation(null);
                }}
              >
                <Space wrap>
                  {PROJECT_TEMPLATES.map((template) => (
                    <Radio.Button key={template.id} value={template.id}>
                      {pickTitle(template, locale)}
                    </Radio.Button>
                  ))}
                </Space>
              </Radio.Group>
            </Card>
            <Card title={t("create.config")}>
              <Form.Item
                label={t("create.config.hint")}
                htmlFor="mzs-create-config"
                validateStatus={validation && !validation.valid ? "error" : undefined}
                help={validation?.text}
              >
                <Input.TextArea
                  id="mzs-create-config"
                  rows={10}
                  value={draft.labelConfig}
                  className="font-mono"
                  onChange={(event) => {
                    setDraft({ ...draft, labelConfig: event.target.value });
                    setValidation(null);
                  }}
                  data-testid="mzs-create-config"
                />
              </Form.Item>
              <Space direction="vertical" size="middle">
                <Button onClick={validate} data-testid="mzs-create-validate">
                  {t("settings.config.validate")}
                </Button>
                <div>
                  <strong>{t("create.preview")}</strong>
                  <div data-testid="mzs-create-preview">
                    {parseLabels(draft.labelConfig).map((label) => (
                      <StatusTag key={label}>{label}</StatusTag>
                    ))}
                  </div>
                </div>
                {submitError && <Alert type="error" showIcon message={submitError} data-testid="mzs-create-error" />}
                {retryNote && <Alert type="info" message={t("create.retrySafe")} data-testid="mzs-create-retry-note" />}
              </Space>
            </Card>
            <div className="flex justify-between gap-tight">
              <Button disabled={submitting} onClick={() => setStep(0)} data-testid="mzs-create-prev">
                {t("create.back")}
              </Button>
              <Button type="primary" htmlType="submit" loading={submitting} data-testid="mzs-create-submit">
                {t("create.submit")}
              </Button>
            </div>
          </>
        )}
      </Form>
      <ShellOverlay
        width={460}
        open={discardOpen}
        title={t("create.discardTitle")}
        onCancel={() => resolveDiscard(false)}
        onOk={() => resolveDiscard(true)}
        okText={t("create.discardAction")}
        okButtonProps={{ danger: true }}
        cancelText={t("create.keepEditing")}
      >
        <p data-testid="mzs-create-discard">{t("create.discardConfirm")}</p>
      </ShellOverlay>
    </div>
  );
};
