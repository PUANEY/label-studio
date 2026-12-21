/**
 * 项目设置弹窗（对照截图 05、06）：常规 / 标注配置 / 标注界面 / 智能标注 / 危险操作。
 *
 * - 常规、标注配置、标注界面：契约里仍走原生项目 PATCH；mock 模式走定开 mock 的同名扩展端点。
 * - 智能标注：GET/PUT /projects/{id}/prelabel-policy；M1 只能保存关闭态。
 * - 危险操作：预览 → 输入项目名确认 → 维护 Job，Job 进度轮询到终态。
 */

import { useEffect, useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  Button,
  Card,
  ColorSwatchGroup,
  ConfirmDialog,
  Input,
  ModalWindow,
  NumberInput,
  Radio,
  RadioGroup,
  Select,
  Spinner,
  TextArea,
  Toggle,
  Typography,
  useToast,
  ToastType,
} from "@humansignal/ui";
import { useAPI } from "../../../providers/ApiProvider";
import {
  mzsKeys,
  useJob,
  useModels,
  useMzsMode,
  usePermissions,
  usePrelabelPolicy,
  useProject,
  usePurgePreview,
  useSubmitPurge,
  useUpdatePrelabelPolicy,
  useUpdateProject,
} from "../../api/hooks";
import { ErrorState, LoadingState, useErrorMessage } from "../../components/StateViews";
import { useI18n, type I18nKey } from "../../i18n";
import type { Job, PrelabelPolicy, PrelabelTrigger, ProjectDetail, PurgeKind, PurgePreview } from "../../types";
import { parseLabels, validateLabelConfig } from "./templates";

type TabKey = "general" | "config" | "interface" | "prelabel" | "danger";

const TABS: TabKey[] = ["general", "config", "interface", "prelabel", "danger"];
const PURGE_KINDS: PurgeKind[] = ["tasks", "annotations", "predictions"];
const TRIGGERS: PrelabelTrigger[] = ["import_sync", "manual", "on_open"];

const jobStateKey = (state: Job["state"]) =>
  state === "queued" || state === "running" || state === "pausing" || state === "canceling"
    ? state === "queued"
      ? "danger.jobState.queued"
      : "danger.jobState.running"
    : state === "succeeded"
      ? "danger.jobState.succeeded"
      : state === "failed" || state === "partial_failed"
        ? "danger.jobState.failed"
        : "danger.jobState.canceled";

interface TabProps {
  detail: ProjectDetail;
  onDirty: (dirty: boolean) => void;
  saveProject: (patch: Record<string, unknown>) => Promise<boolean>;
  saving: boolean;
}

/* ------------------------------------------------------------------ 常规 */

const GeneralTab = ({ detail, onDirty, saveProject, saving }: TabProps) => {
  const { t } = useI18n();
  const project = detail.project;
  const [title, setTitle] = useState(project.title);
  const [description, setDescription] = useState(project.description ?? "");
  const [color, setColor] = useState(project.color ?? "");
  const [sampling, setSampling] = useState(project.sampling ?? "Sequential sampling");
  const [titleError, setTitleError] = useState<string | null>(null);

  useEffect(() => {
    setTitle(project.title);
    setDescription(project.description ?? "");
    setColor(project.color ?? "");
    setSampling(project.sampling ?? "Sequential sampling");
    onDirty(false);
  }, [project.id, project.version]);

  const change = (patch: Partial<{ title: string; description: string; color: string; sampling: string }>) => {
    onDirty(true);
    if (patch.title !== undefined) setTitle(patch.title);
    if (patch.description !== undefined) setDescription(patch.description);
    if (patch.color !== undefined) setColor(patch.color);
    if (patch.sampling !== undefined) setSampling(patch.sampling);
  };

  const save = async () => {
    if (!title.trim()) {
      setTitleError(t("create.error.titleRequired"));
      return;
    }
    setTitleError(null);
    await saveProject({ title: title.trim(), description, color: color || null, sampling });
  };

  return (
    <div className="flex flex-col gap-wide" data-testid="mzs-settings-general">
      <Typography variant="title" size="small">
        {t("settings.general.title")}
      </Typography>
      <Card size="compact">
        <div className="flex flex-col gap-wide max-w-[560px]">
          <label className="flex flex-col gap-tightest text-sm">
            <span>
              {t("create.field.title")} <span className="text-negative-content">*</span>
            </span>
            <Input
              value={title}
              invalid={!!titleError}
              onChange={(event) => change({ title: event.target.value })}
              data-testid="mzs-settings-title"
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
              value={description}
              rows={4}
              placeholder={t("create.field.descriptionPlaceholder")}
              onChange={(event) => change({ description: event.target.value })}
              data-testid="mzs-settings-description"
            />
          </label>

          <div className="flex flex-col gap-tightest">
            <span className="text-sm">{t("settings.general.color")}</span>
            <ColorSwatchGroup value={color || null} onValueChange={(value) => change({ color: value })} />
          </div>

          <div className="flex flex-col gap-tightest">
            <span className="text-sm">{t("settings.general.sampling")}</span>
            <RadioGroup
              name="mzs-settings-sampling"
              value={sampling}
              onValueChange={(value) => change({ sampling: value })}
            >
              <Radio
                value="Sequential sampling"
                label={t("settings.general.sampling.sequential")}
                description={t("settings.general.sampling.sequential.hint")}
              />
              <Radio
                value="Uniform sampling"
                label={t("settings.general.sampling.uniform")}
                description={t("settings.general.sampling.uniform.hint")}
              />
            </RadioGroup>
          </div>

          <p className="text-xs text-neutral-content-subtler">{t("settings.general.statsNote")}</p>

          <div>
            <Button onClick={save} waiting={saving} data-testid="mzs-settings-general-save">
              {t("common.save")}
            </Button>
          </div>
        </div>
      </Card>
    </div>
  );
};

/* ------------------------------------------------------------------ 标注配置 */

const ConfigTab = ({ detail, onDirty, saveProject, saving }: TabProps) => {
  const { t } = useI18n();
  const [config, setConfig] = useState(detail.project.label_config ?? "");
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    setConfig(detail.project.label_config ?? "");
    setMessage(null);
    onDirty(false);
  }, [detail.project.id, detail.project.version]);

  const labels = useMemo(() => parseLabels(config), [config]);

  const validate = () => {
    const reason = validateLabelConfig(config);
    setMessage(
      reason
        ? { tone: "error", text: t("settings.config.invalid", { reason }) }
        : { tone: "ok", text: t("settings.config.valid") },
    );
    return reason === null;
  };

  return (
    <div className="flex flex-col gap-wide" data-testid="mzs-settings-config">
      <Typography variant="title" size="small">
        {t("settings.tab.config")}
      </Typography>
      <Card size="compact">
        <div className="flex flex-col gap-wide">
          <p className="text-sm text-neutral-content-subtler">{t("settings.config.hint")}</p>
          <TextArea
            value={config}
            rows={14}
            className="font-mono text-xs"
            onChange={(event) => {
              setConfig(event.target.value);
              onDirty(true);
            }}
            data-testid="mzs-settings-config-editor"
          />
          <div className="flex flex-wrap items-center gap-tight">
            <Button
              look="outlined"
              variant="neutral"
              size="small"
              onClick={validate}
              data-testid="mzs-settings-config-validate"
            >
              {t("settings.config.validate")}
            </Button>
            {message && (
              <span
                className={`text-sm ${message.tone === "error" ? "text-negative-content" : "text-positive-content"}`}
                role="status"
              >
                {message.text}
              </span>
            )}
          </div>
          <div className="flex flex-wrap gap-tightest">
            {labels.map((label) => (
              <span key={label} className="rounded-small bg-neutral-surface-inset px-tight py-tightest text-xs">
                {label}
              </span>
            ))}
          </div>
          <div>
            <Button
              onClick={async () => {
                if (validate()) await saveProject({ label_config: config });
              }}
              waiting={saving}
              data-testid="mzs-settings-config-save"
            >
              {t("common.save")}
            </Button>
          </div>
        </div>
      </Card>
    </div>
  );
};

/* ------------------------------------------------------------------ 标注界面 */

const InterfaceTab = ({ detail, onDirty, saveProject, saving }: TabProps) => {
  const { t } = useI18n();
  const project = detail.project;
  const [showInstruction, setShowInstruction] = useState(project.show_instruction ?? false);
  const [expertInstruction, setExpertInstruction] = useState(project.expert_instruction ?? "");
  const [collabPredictions, setCollabPredictions] = useState(project.show_collab_predictions ?? false);

  useEffect(() => {
    setShowInstruction(project.show_instruction ?? false);
    setExpertInstruction(project.expert_instruction ?? "");
    setCollabPredictions(project.show_collab_predictions ?? false);
    onDirty(false);
  }, [project.id, project.version]);

  return (
    <div className="flex flex-col gap-wide" data-testid="mzs-settings-interface">
      <Typography variant="title" size="small">
        {t("settings.interface.title")}
      </Typography>
      <Card size="compact">
        <div className="flex flex-col gap-wide max-w-[560px]">
          <Toggle
            checked={showInstruction}
            onChange={(event) => {
              setShowInstruction(event.target.checked);
              onDirty(true);
            }}
            label={t("settings.interface.showInstruction")}
          />
          <label className="flex flex-col gap-tightest text-sm">
            <span>{t("settings.interface.expertInstruction")}</span>
            <TextArea
              value={expertInstruction}
              rows={4}
              placeholder={t("settings.interface.expertInstructionPlaceholder")}
              onChange={(event) => {
                setExpertInstruction(event.target.value);
                onDirty(true);
              }}
            />
          </label>
          <Toggle
            checked={collabPredictions}
            onChange={(event) => {
              setCollabPredictions(event.target.checked);
              onDirty(true);
            }}
            label={t("settings.interface.collabPredictions")}
          />
          <div>
            <Button
              onClick={() =>
                saveProject({
                  show_instruction: showInstruction,
                  expert_instruction: expertInstruction,
                  show_collab_predictions: collabPredictions,
                })
              }
              waiting={saving}
              data-testid="mzs-settings-interface-save"
            >
              {t("common.save")}
            </Button>
          </div>
        </div>
      </Card>
    </div>
  );
};

/* ------------------------------------------------------------------ 智能标注 */

const PrelabelTab = ({ detail, onDirty }: { detail: ProjectDetail; onDirty: (dirty: boolean) => void }) => {
  const { t } = useI18n();
  const toast = useToast();
  const errorMessage = useErrorMessage();
  const { has } = usePermissions();
  const projectId = detail.project.id;
  const policyQuery = usePrelabelPolicy(projectId);
  const updatePolicy = useUpdatePrelabelPolicy();
  const modelsQuery = useModels({ page_size: 100 }, { enabled: has("models.view") });

  const policy = policyQuery.data ?? detail.prelabel_policy;
  const [trigger, setTrigger] = useState<PrelabelTrigger>(policy.trigger);
  const [displayThreshold, setDisplayThreshold] = useState(policy.display_threshold);
  const [acceptThreshold, setAcceptThreshold] = useState(policy.accept_threshold);
  const [autoAccept, setAutoAccept] = useState(policy.auto_accept);

  useEffect(() => {
    setTrigger(policy.trigger);
    setDisplayThreshold(policy.display_threshold);
    setAcceptThreshold(policy.accept_threshold);
    setAutoAccept(policy.auto_accept);
    onDirty(false);
  }, [policy.version]);

  const models = modelsQuery.data?.results ?? [];

  const save = async () => {
    try {
      await updatePolicy.mutateAsync({
        id: projectId,
        version: policy.version,
        policy: {
          // M1 只能保存关闭态；开启由服务端以 PRELABEL_UNAVAILABLE 拒绝。
          enabled: false,
          trigger,
          display_threshold: displayThreshold,
          auto_accept: autoAccept,
          accept_threshold: acceptThreshold,
        },
      });
      toast?.show({ message: t("settings.saved"), type: ToastType.info });
      onDirty(false);
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  return (
    <div className="flex flex-col gap-wide" data-testid="mzs-settings-prelabel">
      <Typography variant="title" size="small">
        {t("settings.prelabel.title")}
      </Typography>
      <Card size="compact">
        <div className="flex flex-col gap-wide max-w-[640px]">
          <div className="flex items-start justify-between gap-wide">
            <div className="flex flex-col gap-tightest">
              <span className="font-medium">{t("create.prelabel.title")}</span>
              <span className="text-sm text-neutral-content-subtler">{t("settings.prelabel.hint")}</span>
            </div>
            <div className="flex items-center gap-tight">
              <Toggle checked={false} disabled onChange={() => undefined} aria-label={t("create.prelabel.enable")} />
              <span className="text-sm text-neutral-content-subtle">{t("settings.prelabel.off")}</span>
            </div>
          </div>

          <label className="flex flex-col gap-tightest text-sm">
            <span>{t("create.prelabel.model")}</span>
            <Select
              value={detail.model_binding?.model_id ?? undefined}
              disabled
              placeholder={t("create.prelabel.modelPlaceholder")}
              options={models.map((model) => ({ value: model.id, label: model.name }))}
              onChange={() => undefined}
            />
            <span className="text-xs text-neutral-content-subtler">{t("create.prelabel.modelHint")}</span>
          </label>

          <a href="/models" className="text-sm text-primary-content hover:underline" data-external>
            {t("settings.prelabel.gotoRegistry")}
          </a>

          <p className="rounded-small bg-primary-background text-primary-content p-tight text-sm" role="note">
            {models.length === 0 ? t("settings.prelabel.noModel") : t("create.prelabel.m1Notice")}
          </p>

          <div className="flex flex-col gap-tightest">
            <span className="text-sm">{t("create.prelabel.trigger")}</span>
            <RadioGroup
              name="mzs-settings-trigger"
              value={trigger}
              onValueChange={(value) => {
                setTrigger(value as PrelabelTrigger);
                onDirty(true);
              }}
            >
              {TRIGGERS.map((item) => (
                <Radio
                  key={item}
                  value={item}
                  label={t(`create.prelabel.trigger.${item}` as I18nKey)}
                  description={t(`create.prelabel.trigger.${item}.hint` as I18nKey)}
                />
              ))}
            </RadioGroup>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-wide">
            <label className="flex flex-col gap-tightest text-sm">
              <span>{t("create.prelabel.display")}</span>
              <NumberInput
                value={displayThreshold}
                min={0}
                max={1}
                step={0.05}
                precision={2}
                onValueChange={(value) => {
                  setDisplayThreshold(value ?? 0);
                  onDirty(true);
                }}
                data-testid="mzs-settings-display-threshold"
              />
            </label>
            <label className="flex flex-col gap-tightest text-sm">
              <span>{t("create.prelabel.autoAccept")}</span>
              <NumberInput
                value={acceptThreshold}
                min={0}
                max={1}
                step={0.05}
                precision={2}
                onValueChange={(value) => {
                  setAcceptThreshold(value ?? 0);
                  onDirty(true);
                }}
              />
            </label>
          </div>

          <Toggle
            checked={autoAccept}
            disabled={!has("prelabel.auto_accept")}
            onChange={(event) => {
              setAutoAccept(event.target.checked);
              onDirty(true);
            }}
            label={t("create.prelabel.autoAccept")}
          />

          <div>
            <Button onClick={save} waiting={updatePolicy.isPending} data-testid="mzs-settings-prelabel-save">
              {t("common.save")}
            </Button>
          </div>
        </div>
      </Card>
    </div>
  );
};

/* ------------------------------------------------------------------ 危险操作 */

const DangerTab = ({ detail }: { detail: ProjectDetail }) => {
  const { t } = useI18n();
  const toast = useToast();
  const errorMessage = useErrorMessage();
  const { has } = usePermissions();
  const canPurge = has("projects.purge");
  const project = detail.project;
  const preview = usePurgePreview();
  const submitPurge = useSubmitPurge();

  const [kind, setKind] = useState<PurgeKind | null>(null);
  const [ticket, setTicket] = useState<PurgePreview | null>(null);
  const [nameInput, setNameInput] = useState("");
  const [jobId, setJobId] = useState<string | null>(null);
  const jobQuery = useJob(jobId ?? undefined, { enabled: !!jobId });

  const openPreview = async (target: PurgeKind) => {
    setKind(target);
    setNameInput("");
    try {
      setTicket(await preview.mutateAsync({ id: project.id, kind: target }));
    } catch (error) {
      setKind(null);
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  const confirm = async () => {
    if (!kind || !ticket) return;
    try {
      const job = await submitPurge.mutateAsync({
        id: project.id,
        version: project.version,
        confirmToken: ticket.confirm_token,
        projectName: nameInput.trim(),
      });
      setJobId(job.id);
      setKind(null);
      setTicket(null);
      toast?.show({ message: t("danger.job", { number: job.number }), type: ToastType.info });
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  const job = jobQuery.data;

  return (
    <div className="flex flex-col gap-wide" data-testid="mzs-settings-danger">
      <Typography variant="title" size="small">
        {t("danger.title")}
      </Typography>
      <p className="text-sm text-neutral-content-subtler">{t("danger.hint")}</p>

      {PURGE_KINDS.map((item) => (
        <Card key={item} size="compact" variant="negative">
          <div className="flex flex-wrap items-center justify-between gap-wide">
            <div className="flex flex-col gap-tightest">
              <span className="font-medium">{t(`danger.${item}` as I18nKey)}</span>
              <span className="text-sm text-neutral-content-subtler">{t(`danger.${item}.hint` as I18nKey)}</span>
            </div>
            <Button
              look="outlined"
              variant="negative"
              disabled={!canPurge}
              onClick={() => openPreview(item)}
              data-testid={`mzs-danger-preview-${item}`}
            >
              {t("danger.preview")}
            </Button>
          </div>
        </Card>
      ))}

      {job && (
        <Card size="compact" data-testid="mzs-danger-job">
          <div className="flex items-center justify-between gap-wide">
            <div className="flex flex-col gap-tightest">
              <span className="font-medium">{job.title}</span>
              <span className="text-sm text-neutral-content-subtler">
                {job.number} · {t(jobStateKey(job.state) as I18nKey)} ·{" "}
                {t("danger.jobProgress", { processed: job.progress.processed, total: job.progress.total })}
              </span>
            </div>
            {["queued", "running"].includes(job.state) && <Spinner size="small" />}
          </div>
          {job.state === "succeeded" && <p className="mt-tight text-sm text-positive-content">{t("danger.done")}</p>}
        </Card>
      )}

      <ModalWindow
        open={kind !== null}
        onOpenChange={(open) => {
          if (!open) {
            setKind(null);
            setTicket(null);
          }
        }}
        title={t("danger.previewTitle")}
        size="small"
        dataTestId="mzs-danger-dialog"
        footer={
          <div className="flex justify-end gap-tight">
            <Button
              look="outlined"
              variant="neutral"
              onClick={() => {
                setKind(null);
                setTicket(null);
              }}
            >
              {t("common.cancel")}
            </Button>
            <Button
              variant="negative"
              disabled={!ticket || nameInput.trim() !== project.title}
              onClick={confirm}
              waiting={submitPurge.isPending}
              data-testid="mzs-danger-submit"
            >
              {t("danger.submit")}
            </Button>
          </div>
        }
      >
        {ticket ? (
          <div className="flex flex-col gap-wide">
            <p className="text-sm">
              {t("danger.previewCount", { n: kind ? (ticket.counts[kind] ?? 0) : 0 })} ·{" "}
              {t(`danger.${kind}` as I18nKey)}
            </p>
            <label className="flex flex-col gap-tightest text-sm">
              <span>
                {t("danger.confirmLabel")}：<strong>{project.title}</strong>
              </span>
              <Input
                value={nameInput}
                onChange={(event) => setNameInput(event.target.value)}
                data-testid="mzs-danger-name"
              />
              {nameInput.trim() !== "" && nameInput.trim() !== project.title && (
                <span className="text-xs text-negative-content">{t("danger.confirmMismatch")}</span>
              )}
            </label>
          </div>
        ) : (
          <LoadingState rows={2} />
        )}
      </ModalWindow>
    </div>
  );
};

/* ------------------------------------------------------------------ 弹窗 */

export const ProjectSettingsModal = ({ projectId, onClose }: { projectId: number; onClose: () => void }) => {
  const { t } = useI18n();
  const toast = useToast();
  const errorMessage = useErrorMessage();
  const api = useAPI();
  const queryClient = useQueryClient();
  const { isMock } = useMzsMode();
  const detailQuery = useProject(projectId);
  const updateProject = useUpdateProject();

  const [tab, setTab] = useState<TabKey>("general");
  const [dirty, setDirty] = useState(false);
  const [closeOpen, setCloseOpen] = useState(false);
  const [saving, setSaving] = useState(false);

  const detail = detailQuery.data;

  const saveProject = async (patch: Record<string, unknown>) => {
    if (!detail) return false;
    setSaving(true);
    try {
      if (isMock) {
        await updateProject.mutateAsync({ id: projectId, version: detail.project.version, patch });
      } else {
        // 契约：常规/标注配置/标注界面仍走原生项目 PATCH。
        await api.callApi("updateProject", { params: { pk: projectId }, body: patch });
        await queryClient.invalidateQueries({ queryKey: mzsKeys.project(projectId) });
      }
      toast?.show({ message: t("settings.saved"), type: ToastType.info });
      setDirty(false);
      return true;
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
      return false;
    } finally {
      setSaving(false);
    }
  };

  const requestClose = () => {
    if (dirty) setCloseOpen(true);
    else onClose();
  };

  return (
    <>
      <ModalWindow
        open
        onOpenChange={(open) => {
          if (!open) requestClose();
        }}
        title={detail ? t("settings.title", { name: detail.project.title }) : t("projects.settings")}
        size="larger"
        dataTestId="mzs-project-settings"
        bodyClassName="p-0"
      >
        {detailQuery.isLoading || !detail ? (
          detailQuery.isError ? (
            <ErrorState error={detailQuery.error} onRetry={() => detailQuery.refetch()} />
          ) : (
            <LoadingState rows={6} />
          )
        ) : (
          <div className="flex flex-col">
            <div
              className="flex items-center gap-tightest border-b border-neutral-border px-wide pt-tight"
              role="tablist"
            >
              {TABS.map((key) => (
                <Button
                  key={key}
                  look="ghost"
                  variant={tab === key ? "primary" : "neutral"}
                  size="small"
                  className={`rounded-b-none border-b-2 ${tab === key ? "border-[var(--mzs-brand)]" : "border-transparent"}`}
                  role="tab"
                  aria-selected={tab === key}
                  onClick={() => setTab(key)}
                  data-testid={`mzs-settings-tab-${key}`}
                >
                  {t(`settings.tab.${key}` as I18nKey)}
                </Button>
              ))}
            </div>

            <div className="p-wide">
              {tab === "general" && (
                <GeneralTab detail={detail} onDirty={setDirty} saveProject={saveProject} saving={saving} />
              )}
              {tab === "config" && (
                <ConfigTab detail={detail} onDirty={setDirty} saveProject={saveProject} saving={saving} />
              )}
              {tab === "interface" && (
                <InterfaceTab detail={detail} onDirty={setDirty} saveProject={saveProject} saving={saving} />
              )}
              {tab === "prelabel" && <PrelabelTab detail={detail} onDirty={setDirty} />}
              {tab === "danger" && <DangerTab detail={detail} />}
            </div>
          </div>
        )}
      </ModalWindow>

      <ConfirmDialog
        open={closeOpen}
        onOpenChange={setCloseOpen}
        title={t("settings.unsavedTitle")}
        okText={t("create.discardAction")}
        cancelText={t("create.keepEditing")}
        buttonLook="negative"
        onOk={() => {
          setCloseOpen(false);
          setDirty(false);
          onClose();
        }}
        dataTestId="mzs-settings-unsaved"
      >
        {t("settings.unsavedConfirm")}
      </ConfirmDialog>
    </>
  );
};

export type { PrelabelPolicy };
