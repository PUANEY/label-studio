/**
 * 项目设置弹窗（对照截图 05、06）：常规 / 标注配置 / 标注界面 / 智能标注 / 危险操作。
 *
 * - 常规、标注配置、标注界面：契约里仍走原生项目 PATCH；mock 模式走定开 mock 的同名扩展端点。
 * - 智能标注：GET/PUT /projects/{id}/prelabel-policy；M1 只能保存关闭态。
 * - 危险操作：预览 → 输入项目名确认 → 维护 Job，Job 进度轮询到终态。
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Button,
  Card,
  ColorSwatchGroup,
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
  invalidateProject,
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
import type { Job, PrelabelTrigger, ProjectDetail, ProjectNativeFields, PurgeKind, PurgePreview } from "../../types";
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
  /** 把当前标签页的保存函数交给弹窗，用于「未保存修改」拦截里的「保存并继续」。 */
  registerSave: (save: (() => Promise<boolean>) | null) => void;
}

/* ------------------------------------------------------------------ 常规 */

const GeneralTab = ({ detail, onDirty, saveProject, registerSave }: TabProps) => {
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

  const save = async (): Promise<boolean> => {
    if (!title.trim()) {
      setTitleError(t("create.error.titleRequired"));
      return false;
    }
    setTitleError(null);
    return saveProject({ title: title.trim(), description, color: color || null, sampling });
  };

  useEffect(() => {
    registerSave(save);
    return () => registerSave(null);
  });

  return (
    <div className="mzs-general-settings" data-testid="mzs-settings-general">
      <Typography variant="title" size="small">
        {t("settings.general.title")}
      </Typography>
      <div className="mzs-settings-fields">
        <div className="flex flex-col gap-wide">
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
        </div>
        <div className="flex flex-col gap-wide">
          <div className="flex flex-col gap-tight">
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
        </div>
      </div>
      <p className="text-sm text-neutral-content-subtler">{t("settings.general.statsNote")}</p>
    </div>
  );
};

/* ------------------------------------------------------------------ 标注配置 */

const ConfigTab = ({ detail, onDirty, saveProject, registerSave }: TabProps) => {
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

  const save = async (): Promise<boolean> => {
    if (!validate()) return false;
    return saveProject({ label_config: config });
  };

  useEffect(() => {
    registerSave(save);
    return () => registerSave(null);
  });

  return (
    <div className="flex flex-col gap-wide" data-testid="mzs-settings-config">
      <Typography variant="title" size="small">
        {t("settings.tab.config")}
      </Typography>
      <div className="flex flex-col gap-base">
        <p className="text-sm text-neutral-content-subtler">{t("settings.config.hint")}</p>
        <TextArea
          value={config}
          rows={10}
          className="font-mono text-sm"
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
      </div>
    </div>
  );
};

/* ------------------------------------------------------------------ 标注界面 */

const InterfaceTab = ({ detail, onDirty, saveProject, registerSave }: TabProps) => {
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

  const save = async (): Promise<boolean> =>
    saveProject({
      show_instruction: showInstruction,
      expert_instruction: expertInstruction,
      show_collab_predictions: collabPredictions,
    });

  useEffect(() => {
    registerSave(save);
    return () => registerSave(null);
  });

  return (
    <div className="flex flex-col gap-wide" data-testid="mzs-settings-interface">
      <Typography variant="title" size="small">
        {t("settings.interface.title")}
      </Typography>
      <div className="flex flex-col gap-wide">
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
      </div>
    </div>
  );
};

/* ------------------------------------------------------------------ 智能标注 */

const PrelabelTab = ({
  updatePolicy,
  detail,
  onDirty,
  registerSave,
}: {
  updatePolicy: ReturnType<typeof useUpdatePrelabelPolicy>;
  detail: ProjectDetail;
  onDirty: (dirty: boolean) => void;
  registerSave: (save: (() => Promise<boolean>) | null) => void;
}) => {
  const { t } = useI18n();
  const toast = useToast();
  const errorMessage = useErrorMessage();
  const { has } = usePermissions();
  const projectId = detail.project.id;
  const policyQuery = usePrelabelPolicy(projectId);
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

  const save = async (): Promise<boolean> => {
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
      return true;
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
      return false;
    }
  };

  useEffect(() => {
    registerSave(save);
    return () => registerSave(null);
  });

  return (
    <div className="mzs-policy" data-testid="mzs-settings-prelabel">
      <div className="flex items-start justify-between gap-wide">
        <div className="flex flex-col gap-tightest">
          <Typography variant="title" size="small">
            {t("settings.prelabel.title")}
          </Typography>
          <span className="text-sm text-neutral-content-subtler">{t("settings.prelabel.hint")}</span>
        </div>
        <div className="flex items-center gap-tight">
          <Toggle checked={false} disabled onChange={() => undefined} aria-label={t("create.prelabel.enable")} />
          <span className="text-sm text-neutral-content-subtle">{t("settings.prelabel.off")}</span>
        </div>
      </div>

      <div className="mzs-policy-columns">
        <div className="flex flex-col gap-normal">
          <label className="flex flex-col gap-tight text-sm">
            <span className="font-medium">{t("create.prelabel.model")}</span>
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
        </div>
        <div className="mzs-policy-trigger flex flex-col">
          <span className="text-sm font-medium">{t("create.prelabel.trigger")}</span>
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
      </div>
      <div className="mzs-policy-thresholds">
        <label className="flex flex-col gap-tight text-sm">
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
        <label className="flex flex-col gap-tight text-sm">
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
        <div className="flex items-center min-h-10">
          <Toggle
            checked={autoAccept}
            disabled={!has("prelabel.auto_accept")}
            onChange={(event) => {
              setAutoAccept(event.target.checked);
              onDirty(true);
            }}
            label={t("create.prelabel.autoAccept")}
          />
        </div>
      </div>
    </div>
  );
};

/* ------------------------------------------------------------------ 危险操作 */

const DangerTab = ({
  detail,
  registerSave,
}: {
  detail: ProjectDetail;
  registerSave: (save: (() => Promise<boolean>) | null) => void;
}) => {
  const { t } = useI18n();
  const toast = useToast();
  const errorMessage = useErrorMessage();
  const { has } = usePermissions();
  const canPurge = has("projects.purge");
  const project = detail.project;
  const preview = usePurgePreview();
  const submitPurge = useSubmitPurge();

  /**
   * 预览凭证与清理类型原子保存：旧请求晚到不会覆盖新请求的凭证（评审 P0-1）。
   * version 记录预览时的项目版本，确认前再校验一次。
   */
  const [pending, setPending] = useState<{ kind: PurgeKind; ticket: PurgePreview | null; version: number } | null>(
    null,
  );
  const requestSeq = useRef(0);
  const [nameInput, setNameInput] = useState("");
  const [jobId, setJobId] = useState<string | null>(null);
  const jobQuery = useJob(jobId ?? undefined, { enabled: !!jobId });

  const closeDialog = () => {
    // 关闭即作废在途请求。
    requestSeq.current += 1;
    setPending(null);
    setNameInput("");
  };

  const openPreview = async (target: PurgeKind) => {
    const seq = ++requestSeq.current;
    setPending({ kind: target, ticket: null, version: project.version });
    setNameInput("");
    try {
      const ticket = await preview.mutateAsync({ id: project.id, kind: target });
      // 期间已关闭或换了类型：丢弃这个过期响应。
      if (seq !== requestSeq.current) return;
      setPending({ kind: target, ticket, version: project.version });
    } catch (error) {
      if (seq !== requestSeq.current) return;
      setPending(null);
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  const confirm = async () => {
    const current = pending;
    if (!current?.ticket) return;
    if (current.version !== project.version) {
      // 项目在预览之后被改过：凭证失效，要求重新预览。
      toast?.show({ message: t("danger.stalePreview"), type: ToastType.error });
      closeDialog();
      return;
    }
    try {
      const job = await submitPurge.mutateAsync({
        id: project.id,
        version: project.version,
        confirmToken: current.ticket.confirm_token,
        projectName: nameInput.trim(),
      });
      setJobId(job.id);
      closeDialog();
      toast?.show({ message: t("danger.job", { number: job.number }), type: ToastType.info });
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  const job = jobQuery.data;

  useEffect(() => {
    registerSave(null);
  }, [registerSave]);

  return (
    <div className="flex flex-col gap-wide" data-testid="mzs-settings-danger">
      <Typography variant="title" size="small">
        {t("danger.title")}
      </Typography>
      <p className="text-sm text-neutral-content-subtler">{t("danger.hint")}</p>

      {PURGE_KINDS.map((item) => (
        <Card key={item} size="compact" variant="negative" className="p-base">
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
        open={pending !== null}
        onOpenChange={(open) => {
          if (!open) closeDialog();
        }}
        title={t("danger.previewTitle")}
        size="small"
        dataTestId="mzs-danger-dialog"
        footer={
          <div className="flex justify-end gap-tight">
            <Button look="outlined" variant="neutral" onClick={closeDialog}>
              {t("common.cancel")}
            </Button>
            <Button
              variant="negative"
              disabled={!pending?.ticket || nameInput.trim() !== project.title}
              onClick={confirm}
              waiting={submitPurge.isPending}
              data-testid="mzs-danger-submit"
            >
              {t("danger.submit")}
            </Button>
          </div>
        }
      >
        {pending?.ticket ? (
          <div className="flex flex-col gap-wide">
            <p className="text-sm">
              {t("danger.previewCount", { n: pending.ticket.counts[pending.kind] ?? 0 })} ·{" "}
              {t(`danger.${pending.kind}` as I18nKey)}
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

/* ------------------------------------------------------------------ 页面主体 */

type SettingsAction =
  | { kind: "tab"; tab: TabKey }
  | { kind: "close" }
  | { kind: "navigate"; continueCallback?: () => void; cancelCallback?: () => void };

interface ProjectSettingsControllerOptions {
  projectId: number;
  onClose?: () => void;
  onProjectSaved?: () => void;
}

const useProjectSettingsController = ({ projectId, onClose, onProjectSaved }: ProjectSettingsControllerOptions) => {
  const { t } = useI18n();
  const toast = useToast();
  const errorMessage = useErrorMessage();
  const api = useAPI();
  const queryClient = useQueryClient();
  const { isMock } = useMzsMode();
  const detailQuery = useProject(projectId);
  const updateProject = useUpdateProject();

  const updatePolicy = useUpdatePrelabelPolicy();
  const [tab, setTab] = useState<TabKey>("general");
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [pendingAction, setPendingAction] = useState<SettingsAction | null>(null);
  const [resolving, setResolving] = useState(false);
  const resolvingRef = useRef(false);
  const saveRef = useRef<(() => Promise<boolean>) | null>(null);

  const requestNavigation = useCallback((callbacks: Omit<Extract<SettingsAction, { kind: "navigate" }>, "kind">) => {
    setPendingAction({ kind: "navigate", ...callbacks });
  }, []);

  const registerSave = useCallback((save: (() => Promise<boolean>) | null) => {
    saveRef.current = save;
  }, []);

  // The MZS detail endpoint supplies a summary, not the native editable settings.
  const nativeQuery = useQuery({
    queryKey: [...mzsKeys.project(projectId), "settings"],
    enabled: !isMock && !!detailQuery.data,
    retry: false,
    queryFn: async () => {
      const response = await api.callApi<ProjectNativeFields>("project", { params: { pk: projectId } });
      if (!response?.$meta?.ok) throw response;
      const { label_config, sampling, show_instruction, expert_instruction, show_collab_predictions } = response;
      return { label_config, sampling, show_instruction, expert_instruction, show_collab_predictions };
    },
  });
  const detail = useMemo(() => {
    if (isMock) return detailQuery.data;
    if (!detailQuery.data || !nativeQuery.data) return undefined;
    return { ...detailQuery.data, project: { ...detailQuery.data.project, ...nativeQuery.data } };
  }, [detailQuery.data, nativeQuery.data, isMock]);

  const saveProject = async (patch: Record<string, unknown>) => {
    if (!detail) return false;
    setSaving(true);
    try {
      if (isMock) {
        await updateProject.mutateAsync({ id: projectId, version: detail.project.version, patch });
      } else {
        // 契约：常规/标注配置/标注界面仍走原生项目 PATCH。
        const response = await api.callApi("updateProject", { params: { pk: projectId }, body: patch });
        if (!response?.$meta?.ok) throw response;
        await Promise.all([onProjectSaved?.(), invalidateProject(queryClient, projectId)]);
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

  const proceed = (action: SettingsAction) => {
    setPendingAction(null);
    setDirty(false);
    if (action.kind === "tab") setTab(action.tab);
    else if (action.kind === "navigate") action.continueCallback?.();
    else onClose?.();
  };

  const cancelPending = () => {
    if (resolvingRef.current) return;
    if (pendingAction?.kind === "navigate") pendingAction.cancelCallback?.();
    setPendingAction(null);
  };

  const requestTab = (next: TabKey) => {
    if (next === tab) return;
    if (dirty) setPendingAction({ kind: "tab", tab: next });
    else setTab(next);
  };

  const requestClose = () => {
    if (dirty) setPendingAction({ kind: "close" });
    else onClose?.();
  };

  const save = useCallback(() => {
    void saveRef.current?.();
  }, []);

  const saveAndProceed = async () => {
    if (!pendingAction || resolvingRef.current || saving || updatePolicy.isPending) return;
    resolvingRef.current = true;
    setResolving(true);
    try {
      const ok = await saveRef.current?.();
      if (ok) proceed(pendingAction);
    } finally {
      resolvingRef.current = false;
      setResolving(false);
    }
  };

  return {
    detail,
    detailQuery,
    nativeQuery,
    tab,
    requestTab,
    setDirty,
    save,
    saving,
    policySaving: updatePolicy.isPending,
    updatePolicy,
    registerSave,
    saveProject,
    pendingAction,
    dirty,
    resolving,
    cancelPending,
    requestNavigation,
    requestClose,
    proceed,
    saveAndProceed,
  };
};

type ProjectSettingsController = ReturnType<typeof useProjectSettingsController>;

const ProjectSettingsContent = ({ controller }: { controller: ProjectSettingsController }) => {
  const { t } = useI18n();
  const { detail, detailQuery, nativeQuery, tab, requestTab, setDirty, saveProject, registerSave, updatePolicy } =
    controller;

  if (detailQuery.isLoading || !detail) {
    return detailQuery.isError || nativeQuery.isError ? (
      <ErrorState
        error={detailQuery.error ?? nativeQuery.error}
        onRetry={() => (detailQuery.isError ? detailQuery.refetch() : nativeQuery.refetch())}
      />
    ) : (
      <LoadingState rows={6} />
    );
  }

  return (
    <div className="flex flex-col">
      <div className="flex items-center gap-tightest border-b border-neutral-border px-wide pt-tight" role="tablist">
        {TABS.map((key) => (
          <Button
            key={key}
            look="ghost"
            variant={tab === key ? "primary" : "neutral"}
            size="small"
            className={`rounded-b-none border-b-2 ${tab === key ? "border-[var(--mzs-brand)]" : "border-transparent"}`}
            role="tab"
            aria-selected={tab === key}
            onClick={() => requestTab(key)}
            data-testid={`mzs-settings-tab-${key}`}
          >
            {t(`settings.tab.${key}` as I18nKey)}
          </Button>
        ))}
      </div>

      <div className={tab === "general" || tab === "prelabel" ? "p-0" : "p-8"}>
        {tab === "general" && (
          <GeneralTab detail={detail} onDirty={setDirty} saveProject={saveProject} registerSave={registerSave} />
        )}
        {tab === "config" && (
          <ConfigTab detail={detail} onDirty={setDirty} saveProject={saveProject} registerSave={registerSave} />
        )}
        {tab === "interface" && (
          <InterfaceTab detail={detail} onDirty={setDirty} saveProject={saveProject} registerSave={registerSave} />
        )}
        {tab === "prelabel" && (
          <PrelabelTab updatePolicy={updatePolicy} detail={detail} onDirty={setDirty} registerSave={registerSave} />
        )}
        {tab === "danger" && <DangerTab detail={detail} registerSave={registerSave} />}
      </div>
    </div>
  );
};

const ProjectSettingsUnsavedDialog = ({ controller }: { controller: ProjectSettingsController }) => {
  const { t } = useI18n();
  const { pendingAction, cancelPending, proceed, saveAndProceed, resolving, saving, policySaving } = controller;
  const busy = resolving || saving || policySaving;

  return (
    <ModalWindow
      open={pendingAction !== null}
      onOpenChange={(open) => {
        if (!open && !busy) cancelPending();
      }}
      title={t("settings.unsavedTitle")}
      description={t("settings.unsavedConfirm")}
      size="small"
      placement="center"
      dataTestId="mzs-settings-unsaved"
      footer={
        <div className="flex justify-end gap-tight">
          <Button
            look="outlined"
            variant="neutral"
            onClick={cancelPending}
            disabled={busy}
            data-testid="mzs-unsaved-keep"
          >
            {t("settings.unsavedKeep")}
          </Button>
          <Button
            look="outlined"
            variant="negative"
            onClick={() => pendingAction && proceed(pendingAction)}
            disabled={busy}
            data-testid="mzs-unsaved-discard"
          >
            {t("settings.unsavedDiscard")}
          </Button>
          <Button onClick={saveAndProceed} waiting={busy} data-testid="mzs-unsaved-save">
            {t("settings.unsavedSave")}
          </Button>
        </div>
      }
    >
      <span className="sr-only">{t("settings.unsavedConfirm")}</span>
    </ModalWindow>
  );
};

/* ------------------------------------------------------------------ 弹窗 */

export const ProjectSettingsModal = ({
  projectId,
  onClose,
  onProjectSaved,
}: {
  projectId: number;
  onClose: () => void;
  onProjectSaved?: () => void;
}) => {
  const { t } = useI18n();
  const controller = useProjectSettingsController({ projectId, onClose, onProjectSaved });
  const { detail, tab, save, saving, policySaving, requestClose } = controller;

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
        footer={
          tab !== "danger" && detail ? (
            <Button
              onClick={save}
              waiting={tab === "prelabel" ? policySaving : saving}
              data-testid={`mzs-settings-${tab}-save`}
            >
              {t("common.save")}
            </Button>
          ) : undefined
        }
        bodyClassName="p-0"
      >
        <ProjectSettingsContent controller={controller} />
      </ModalWindow>

      <ProjectSettingsUnsavedDialog controller={controller} />
    </>
  );
};

export { ProjectSettingsContent, ProjectSettingsUnsavedDialog, useProjectSettingsController };
export type { ProjectSettingsController };
