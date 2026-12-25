/**
 * 项目设置弹窗（对照截图 05、06）：常规 / 标注配置 / 标注界面 / 智能标注 / 危险操作。
 *
 * - 常规、标注配置、标注界面：契约里仍走原生项目 PATCH；mock 模式走定开 mock 的同名扩展端点。
 * - 智能标注：GET/PUT /projects/{id}/prelabel-policy；启用时校验现有模型绑定。
 * - 危险操作：输入项目名确认 → 维护 Job，Job 进度轮询到终态。
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { MzsApiError } from "../../api/client";
import {
  mzsKeys,
  useCheckCompatibility,
  useJob,
  useModels,
  usePermissions,
  usePrelabelPolicy,
  usePurgePreview,
  useSubmitPurge,
  useUpdateModelBinding,
  type useUpdatePrelabelPolicy,
} from "../../api/hooks";
import { ErrorState, LoadingState, NoPermissionState, useErrorMessage } from "../../components/StateViews";
import { ProjectColorPicker } from "../../components/ProjectColor/ProjectColorPicker";
import { DangerConfirm, ShellOverlay, StatusTag, useMzsAntApp } from "../../ui";
import { Alert, Button, Card, Form, Input, Radio, Spin, Switch, Tabs } from "../../ui/antd";
import { PrelabelPolicySection, type PrelabelPolicyDraft } from "../../features/prelabel";
import styles from "./settings.module.css";
import { useI18n, type I18nKey } from "../../i18n";
import type { Compatibility, Job, ModelBinding, ProjectDetail, PurgeKind, PurgePreview } from "../../types";
import { parseLabels, validateLabelConfig } from "./templates";

import {
  SETTINGS_TABS,
  useProjectSettingsController,
  type ProjectSettingsController,
  type SettingsTab,
} from "./useProjectSettingsController";

const PURGE_KINDS: PurgeKind[] = ["tasks", "annotations", "predictions"];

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
  /** 保存或切换页面请求进行中：禁用自定义控件，避免保存期间改色被静默丢弃。 */
  isBusy: boolean;
  /** 真实 PATCH 已成功但后续读取尚未确认服务端颜色时，提示当前颜色待确认。 */
  colorPendingConfirmation?: boolean;
}

/* ------------------------------------------------------------------ 常规 */

const GeneralTab = ({
  detail,
  onDirty,
  saveProject,
  registerSave,
  isBusy,
  colorPendingConfirmation = false,
}: TabProps) => {
  const { t } = useI18n();
  const project = detail.project;
  const serverColor = project.color ?? "";
  // Keep the user's explicit colour choice separate from the latest detail snapshot.
  // A same-version detail refresh can therefore update the display without making an
  // untouched colour look dirty, while an in-progress choice still survives a refresh.
  const [colorIntent, setColorIntent] = useState<{ value: string | null } | null>(null);
  const color = colorIntent ? colorIntent.value : serverColor;
  const [title, setTitle] = useState(project.title);
  const [description, setDescription] = useState(project.description ?? "");
  const [sampling, setSampling] = useState(project.sampling ?? "Sequential sampling");
  const [titleError, setTitleError] = useState<string | null>(null);
  const draftDirty = useRef(false);
  const projectIdRef = useRef(project.id);

  useEffect(() => {
    const projectChanged = projectIdRef.current !== project.id;
    if (projectChanged) {
      projectIdRef.current = project.id;
      draftDirty.current = false;
    }
    // A same-project version refresh (for example after a 409 conflict) updates the
    // server baseline but must not discard the user's draft; only an explicit
    // successful save or switching project clears it.
    if (!projectChanged && draftDirty.current) return;
    setTitle(project.title);
    setDescription(project.description ?? "");
    setColorIntent(null);
    setSampling(project.sampling ?? "Sequential sampling");
    draftDirty.current = false;
    onDirty(false);
  }, [project.id, project.version]);

  const change = (patch: Partial<{ title: string; description: string; color: string; sampling: string }>) => {
    draftDirty.current = true;
    onDirty(true);
    if (patch.title !== undefined) setTitle(patch.title);
    if (patch.description !== undefined) setDescription(patch.description);
    if (patch.color !== undefined) setColorIntent({ value: patch.color || null });
    if (patch.sampling !== undefined) setSampling(patch.sampling);
  };

  const save = async (): Promise<boolean> => {
    if (!title.trim()) {
      setTitleError(t("create.error.titleRequired"));
      return false;
    }
    setTitleError(null);
    const patch: Record<string, string | null> = {
      title: title.trim(),
      description,
      sampling,
    };
    // Only an explicit user change/clear writes colour; untouched legacy colours
    // (including 8-digit HEX) stay out of the native PATCH.
    if (colorIntent && colorIntent.value !== serverColor) patch.color = colorIntent.value;
    const saved = await saveProject(patch);
    if (saved) {
      draftDirty.current = false;
      setColorIntent(null);
    }
    return saved;
  };

  useEffect(() => {
    registerSave(save);
    return () => registerSave(null);
  });

  return (
    <div className={styles.fields} data-testid="mzs-settings-general">
      <div className={styles.columns}>
        <div className="flex flex-col gap-wide">
          <label className="flex flex-col gap-tightest text-sm">
            <span>
              {t("create.field.title")} <span className="text-negative-content">*</span>
            </span>
            <Input
              value={title}
              status={titleError ? "error" : undefined}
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
            <Input.TextArea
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
            <span id="mzs-settings-color-label" className="text-sm">
              {t("settings.general.color")}
            </span>
            <div className="flex flex-wrap items-center gap-tight">
              <ProjectColorPicker
                value={color}
                onChange={(next) => change({ color: next })}
                disabled={isBusy}
                aria-labelledby="mzs-settings-color-label"
              />
              <Button
                type="link"
                size="small"
                disabled={!color || isBusy}
                onClick={() => change({ color: "" })}
                data-testid="mzs-settings-color-clear"
              >
                {t("settings.general.color.clear")}
              </Button>
            </div>
            {colorPendingConfirmation && (
              <span
                className="text-xs text-neutral-content-subtler"
                role="status"
                data-testid="mzs-settings-color-unconfirmed"
              >
                {t("settings.general.color.unconfirmed")}
              </span>
            )}
          </div>

          <div className="flex flex-col gap-tightest">
            <span id="mzs-settings-sampling-label" className="text-sm">
              {t("settings.general.sampling")}
            </span>
            <Radio.Group
              name="mzs-settings-sampling"
              aria-labelledby="mzs-settings-sampling-label"
              value={sampling}
              onChange={(event) => change({ sampling: event.target.value })}
              className="flex flex-col gap-tight"
            >
              <Radio value="Sequential sampling">
                {t("settings.general.sampling.sequential")}
                <small className={styles.radioHelp}>{t("settings.general.sampling.sequential.hint")}</small>
              </Radio>
              <Radio value="Uniform sampling">
                {t("settings.general.sampling.uniform")}
                <small className={styles.radioHelp}>{t("settings.general.sampling.uniform.hint")}</small>
              </Radio>
            </Radio.Group>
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
  const draftDirty = useRef(false);
  const projectIdRef = useRef(detail.project.id);

  useEffect(() => {
    const projectChanged = projectIdRef.current !== detail.project.id;
    if (projectChanged) {
      projectIdRef.current = detail.project.id;
      draftDirty.current = false;
    }
    if (!projectChanged && draftDirty.current) return;
    setConfig(detail.project.label_config ?? "");
    setMessage(null);
    draftDirty.current = false;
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
      <div className="flex flex-col gap-base">
        <p className="text-sm text-neutral-content-subtler" id="mzs-settings-config-hint">
          {t("settings.config.hint")}
        </p>
        <Input.TextArea
          aria-labelledby="mzs-settings-config-hint"
          value={config}
          rows={10}
          className="font-mono text-sm"
          onChange={(event) => {
            draftDirty.current = true;
            setConfig(event.target.value);
            onDirty(true);
          }}
          data-testid="mzs-settings-config-editor"
        />
        <div className="flex flex-wrap items-center gap-tight">
          <Button size="small" onClick={validate} data-testid="mzs-settings-config-validate">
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
            <StatusTag key={label}>{label}</StatusTag>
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
  const draftDirty = useRef(false);
  const projectIdRef = useRef(project.id);

  useEffect(() => {
    const projectChanged = projectIdRef.current !== project.id;
    if (projectChanged) {
      projectIdRef.current = project.id;
      draftDirty.current = false;
    }
    if (!projectChanged && draftDirty.current) return;
    setShowInstruction(project.show_instruction ?? false);
    setExpertInstruction(project.expert_instruction ?? "");
    setCollabPredictions(project.show_collab_predictions ?? false);
    draftDirty.current = false;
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
      <div className="flex flex-col gap-wide">
        <label className={styles.switchRow}>
          {t("settings.interface.showInstruction")}
          <Switch
            checked={showInstruction}
            aria-label={t("settings.interface.showInstruction")}
            onChange={(checked) => {
              draftDirty.current = true;
              setShowInstruction(checked);
              onDirty(true);
            }}
          />
        </label>
        <label className="flex flex-col gap-tightest text-sm">
          <span>{t("settings.interface.expertInstruction")}</span>
          <Input.TextArea
            value={expertInstruction}
            rows={4}
            placeholder={t("settings.interface.expertInstructionPlaceholder")}
            onChange={(event) => {
              draftDirty.current = true;
              setExpertInstruction(event.target.value);
              onDirty(true);
            }}
          />
        </label>
        <label className={styles.switchRow}>
          {t("settings.interface.collabPredictions")}
          <Switch
            checked={collabPredictions}
            aria-label={t("settings.interface.collabPredictions")}
            onChange={(checked) => {
              draftDirty.current = true;
              setCollabPredictions(checked);
              onDirty(true);
            }}
          />
        </label>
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
  onDirty: TabProps["onDirty"];
  registerSave: TabProps["registerSave"];
}) => {
  const { t } = useI18n();
  const errorMessage = useErrorMessage();
  const { message } = useMzsAntApp();
  const { has } = usePermissions();
  const queryClient = useQueryClient();
  const canViewModels = has("models.view");
  const canConfigure = has("projects.change") && has("prelabel.manage");
  const canUnbindModel = has("projects.change") && canViewModels && has("models.bind");
  const canAutoAccept = canConfigure && has("prelabel.auto_accept");
  const projectId = detail.project.id;
  const policyQuery = usePrelabelPolicy(projectId);
  const modelsQuery = useModels({ page_size: 100 }, { enabled: canViewModels });
  const updateBinding = useUpdateModelBinding();
  const { mutateAsync: checkCompatibility } = useCheckCompatibility();
  const binding = canViewModels ? detail.model_binding : null;
  const labelConfig = detail.project.label_config;
  const [edit, setEdit] = useState<{ version: number; value: PrelabelPolicyDraft }>();
  const [versionConflict, setVersionConflict] = useState(false);
  const [check, setCheck] = useState<{
    binding: ModelBinding;
    labelConfig: string | undefined;
    result: Compatibility | null;
  }>();
  const [checkAttempt, retryCheck] = useState(0);
  const [unbindConfirm, setUnbindConfirm] = useState(false);
  const [unbindError, setUnbindError] = useState<unknown>();
  const [revalidateError, setRevalidateError] = useState<unknown>();
  const [revalidating, setRevalidating] = useState(false);
  const policy = policyQuery.data ?? detail.prelabel_policy;
  const boundModelName = modelsQuery.data?.results.find((model) => model.id === binding?.model_id)?.name;
  const value = { ...(edit?.value ?? policy), model_id: binding?.model_id ?? null };
  const disabled = !canConfigure || !policyQuery.data || updatePolicy.isLoading || versionConflict;
  const currentCheck = check?.binding === binding && check?.labelConfig === labelConfig ? check : undefined;

  const revalidateBinding = async () => {
    if (!binding || !canUnbindModel || revalidating) return;
    setRevalidateError(undefined);
    setRevalidating(true);
    try {
      const result = await checkCompatibility({
        id: binding.model_id,
        projectId,
        labelMap: binding.label_map ?? {},
      });
      setCheck({ binding, labelConfig, result });
      if (!result.compatible || result.endpoint_revision !== binding.endpoint_revision) {
        setRevalidateError(
          new Error(result.issues?.[0]?.message ?? t("error.MODEL_REVISION_CHANGED")),
        );
        return;
      }
      await updateBinding.mutateAsync({
        id: projectId,
        projectVersion: detail.project.version,
        modelId: binding.model_id,
        labelMap: binding.label_map ?? {},
        expectedEndpointRevision: result.endpoint_revision,
      });
      message.success(t("settings.prelabel.revalidated"));
    } catch (error) {
      setRevalidateError(error);
    } finally {
      setRevalidating(false);
    }
  };

  useEffect(() => {
    if (!canConfigure || !binding || binding.requires_revalidation) return;
    let current = true;
    void checkCompatibility({ id: binding.model_id, projectId, labelMap: binding.label_map }).then(
      (result) => {
        if (current) setCheck({ binding, labelConfig, result });
      },
      () => {
        if (current) setCheck({ binding, labelConfig, result: null });
      },
    );
    return () => {
      current = false;
    };
  }, [binding, canConfigure, checkCompatibility, labelConfig, projectId, checkAttempt]);

  const enableBlockedReason = (() => {
    if (!canConfigure) return;
    if (!canViewModels) return t("settings.prelabel.modelAccessRequired");
    if (!binding) return t("settings.prelabel.bindingRequired");
    if (binding.requires_revalidation) return t("error.MODEL_REVISION_CHANGED");
    if (!currentCheck) return t("settings.prelabel.checkingBinding");
    const result = currentCheck.result;
    if (!result) return t("settings.prelabel.checkBindingFailed");
    if (result.endpoint_revision !== binding.endpoint_revision) return t("error.MODEL_REVISION_CHANGED");
    if (
      !result.compatible ||
      result.config_revision !== binding.config_digest ||
      !result.capabilities.modes.includes(value.trigger === "on_open" ? "interactive" : "batch")
    ) {
      return t("models.bindIncompatible", { reason: result.issues?.[0]?.message ?? t("error.INCOMPATIBLE_CONFIG") });
    }
  })();

  useEffect(() => {
    registerSave(async () => {
      if (disabled || !edit) return false;
      const { enabled, trigger, display_threshold, auto_accept, accept_threshold } = edit.value;
      if (display_threshold < 0 || display_threshold > accept_threshold || accept_threshold > 1) return false;
      if (enabled && enableBlockedReason) throw new Error(enableBlockedReason);
      if (auto_accept && !canAutoAccept)
        throw new MzsApiError({ status: 403, code: "PERMISSION_DENIED", message: t("error.PERMISSION_DENIED") });
      try {
        const saved = await updatePolicy.mutateAsync({
          id: projectId,
          version: edit.version,
          policy: { enabled, trigger, display_threshold, auto_accept, accept_threshold },
        });
        queryClient.setQueryData(mzsKeys.policy(projectId), saved);
        setEdit(undefined);
        return true;
      } catch (error) {
        if (error instanceof MzsApiError && error.code === "VERSION_CONFLICT") setVersionConflict(true);
        throw error;
      }
    });
    return () => registerSave(null);
  });

  return (
    <div className={styles.fields} data-testid="mzs-settings-prelabel">
      {policyQuery.isError && <ErrorState error={policyQuery.error} onRetry={policyQuery.refetch} />}
      {versionConflict && (
        <Alert
          type="warning"
          showIcon
          message={t("error.VERSION_CONFLICT")}
          action={
            <Button
              loading={policyQuery.isFetching}
              onClick={async () => {
                const latest = await policyQuery.refetch();
                if (!latest.isSuccess) return;
                setEdit(undefined);
                setVersionConflict(false);
                onDirty(false);
              }}
            >
              {t("settings.prelabel.reloadPolicy")}
            </Button>
          }
        />
      )}
      <PrelabelPolicySection
        value={value}
        onChange={(next) => {
          if (disabled || (next.enabled && !value.enabled && enableBlockedReason)) return;
          setEdit({ version: edit?.version ?? policy.version, value: next });
          onDirty(true);
        }}
        models={canViewModels ? (modelsQuery.data?.results ?? []) : []}
        loading={canViewModels && modelsQuery.isLoading}
        disabled={disabled}
        canBindModel={false}
        canAutoAccept={canAutoAccept}
        enableBlockedReason={enableBlockedReason}
      />
      {canViewModels && binding && (
        <Card size="small" title={t("settings.prelabel.boundModel")} data-testid="mzs-settings-bound-model">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span>{boundModelName ?? `#${binding.model_id}`}</span>
            {canUnbindModel && (
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  onClick={() => void revalidateBinding()}
                  loading={revalidating}
                  disabled={revalidating || updateBinding.isLoading}
                  data-testid="mzs-settings-revalidate-binding"
                >
                  {t("settings.prelabel.revalidate")}
                </Button>
                <Button
                  danger
                  onClick={() => {
                    setUnbindError(undefined);
                    setUnbindConfirm(true);
                  }}
                  data-testid="mzs-settings-unbind-model"
                >
                  {t("models.unbind")}
                </Button>
              </div>
            )}
          </div>
        </Card>
      )}
      {revalidateError && (
        <Alert type="error" showIcon message={errorMessage(revalidateError)} data-testid="mzs-settings-revalidate-error" />
      )}
      {unbindError && <Alert type="error" showIcon message={errorMessage(unbindError)} />}
      {canUnbindModel && binding && (
        <DangerConfirm
          open={unbindConfirm}
          title={t("models.unbindTitle")}
          confirmText={t("models.unbind")}
          cancelText={t("common.cancel")}
          loading={updateBinding.isLoading}
          onCancel={() => setUnbindConfirm(false)}
          onConfirm={async () => {
            setUnbindError(undefined);
            try {
              await updateBinding.mutateAsync({
                id: projectId,
                projectVersion: detail.project.version,
                modelId: null,
              });
              setUnbindConfirm(false);
            } catch (error) {
              setUnbindError(error);
            }
          }}
        >
          {t("models.unbindConfirm", {
            model: boundModelName ?? `#${binding.model_id}`,
            project: detail.project.title,
          })}
        </DangerConfirm>
      )}
      {currentCheck?.result === null && (
        <Button
          onClick={() => {
            setCheck(undefined);
            retryCheck((attempt) => attempt + 1);
          }}
        >
          {t("common.retry")}
        </Button>
      )}
      {canViewModels && (
        <Link to="/models" data-external>
          {t("settings.prelabel.gotoRegistry")}
        </Link>
      )}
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
  const { message } = useMzsAntApp();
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

  const beginPurge = async (target: PurgeKind) => {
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
      message.error(errorMessage(error));
    }
  };

  const confirm = async () => {
    const current = pending;
    if (!current?.ticket || !canPurge || submitPurge.isLoading || nameInput.trim() !== project.title) return;
    if (current.version !== project.version) {
      // 项目在取得清理确认凭证后被改过：凭证失效，要求重新打开清理确认。
      message.error(t("danger.stalePreview"));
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
      message.success(t("danger.job", { number: job.number }));
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const job = jobQuery.data;

  useEffect(() => {
    registerSave(null);
    return () => {
      requestSeq.current += 1;
    };
  }, [registerSave]);

  return (
    <div className="flex flex-col gap-wide" data-testid="mzs-settings-danger">
      <Alert type="warning" showIcon message={t("danger.hint")} />

      {PURGE_KINDS.map((item) => (
        <Card key={item} size="small">
          <div className="flex flex-wrap items-center justify-between gap-wide">
            <div className="flex flex-col gap-tightest">
              <span className="font-medium">{t(`danger.${item}` as I18nKey)}</span>
              <span className="text-sm text-neutral-content-subtler">{t(`danger.${item}.hint` as I18nKey)}</span>
            </div>
            <Button
              danger
              disabled={!canPurge}
              onClick={() => void beginPurge(item)}
              data-testid={`mzs-danger-clear-${item}`}
            >
              {t("danger.clear")}
            </Button>
          </div>
        </Card>
      ))}

      {job && (
        <Card size="small" data-testid="mzs-danger-job">
          <div className="flex items-center justify-between gap-wide">
            <div className="flex flex-col gap-tightest">
              <span className="font-medium">{job.title}</span>
              <span className="text-sm text-neutral-content-subtler">
                {job.number} · {t(jobStateKey(job.state) as I18nKey)} ·{" "}
                {t("danger.jobProgress", { processed: job.progress.processed, total: job.progress.total })}
              </span>
            </div>
            {["queued", "running"].includes(job.state) && <Spin size="small" />}
          </div>
          {job.state === "succeeded" && <p className="mt-tight text-sm text-positive-content">{t("danger.done")}</p>}
        </Card>
      )}

      <ShellOverlay
        open={pending !== null}
        width={460}
        onCancel={submitPurge.isLoading ? undefined : closeDialog}
        closable={!submitPurge.isLoading}
        keyboard={!submitPurge.isLoading}
        maskClosable={false}
        title={t("danger.confirmTitle")}
        footer={
          <>
            <Button disabled={submitPurge.isLoading} onClick={closeDialog}>
              {t("common.cancel")}
            </Button>
            <Button
              type="primary"
              danger
              disabled={!pending?.ticket || nameInput.trim() !== project.title}
              onClick={confirm}
              loading={submitPurge.isLoading}
              data-testid="mzs-danger-submit"
            >
              {t("danger.clear")}
            </Button>
          </>
        }
      >
        <div data-testid="mzs-danger-dialog">
          {pending?.ticket ? (
            <div className="flex flex-col gap-wide">
              <p className="text-sm">{t(`danger.${pending.kind}` as I18nKey)}</p>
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
        </div>
      </ShellOverlay>
    </div>
  );
};

export const ProjectSettingsContent = ({ controller }: { controller: ProjectSettingsController }) => {
  const { t } = useI18n();
  const {
    access,
    allowed,
    detail,
    detailQuery,
    nativeQuery,
    tab,
    requestTab,
    setDirty,
    saveProject,
    registerSave,
    updatePolicy,
    colorPendingConfirmation,
  } = controller;

  if (access.isError) return <ErrorState error={access.error} onRetry={access.refetch} />;
  if (access.isLoading) return <LoadingState rows={6} />;
  if (!allowed) return <NoPermissionState />;
  if (!detail) {
    const failed = detailQuery.isError ? detailQuery : nativeQuery.isError ? nativeQuery : null;
    return failed ? <ErrorState error={failed.error} onRetry={failed.refetch} /> : <LoadingState rows={6} />;
  }

  const isBusy = controller.saving || controller.pending !== null;
  const tabProps = { detail, onDirty: setDirty, saveProject, registerSave, isBusy, colorPendingConfirmation };
  const panels = {
    general: <GeneralTab {...tabProps} />,
    config: <ConfigTab {...tabProps} />,
    interface: <InterfaceTab {...tabProps} />,
    prelabel: <PrelabelTab {...tabProps} updatePolicy={updatePolicy} />,
    danger: <DangerTab detail={detail} registerSave={registerSave} />,
  };
  return (
    <Form component={false} disabled={isBusy}>
      <Tabs
        activeKey={tab}
        onChange={(key) => requestTab(key as SettingsTab)}
        items={SETTINGS_TABS.map((key) => ({
          key,
          label: <span data-testid={`mzs-settings-tab-${key}`}>{t(`settings.tab.${key}`)}</span>,
          children: key === tab ? <div className={styles.panel}>{panels[key]}</div> : null,
        }))}
      />
      {controller.saveError && !controller.pending && <Alert type="error" showIcon message={controller.saveError} />}
    </Form>
  );
};

export const ProjectSettingsUnsavedDialog = ({ controller }: { controller: ProjectSettingsController }) => {
  const { t } = useI18n();
  const { pending, cancelPending, discard, save, saving, saveError } = controller;
  return (
    <ShellOverlay
      width={520}
      open={pending !== null}
      centered
      zIndex={1100}
      onCancel={saving ? undefined : cancelPending}
      closable={!saving}
      keyboard={!saving}
      maskClosable={false}
      title={t("settings.unsavedTitle")}
      footer={
        <>
          <Button onClick={cancelPending} disabled={saving} data-testid="mzs-unsaved-keep">
            {t("settings.unsavedKeep")}
          </Button>
          <Button danger onClick={discard} disabled={saving} data-testid="mzs-unsaved-discard">
            {t("settings.unsavedDiscard")}
          </Button>
          <Button type="primary" onClick={() => void save(true)} loading={saving} data-testid="mzs-unsaved-save">
            {t("settings.unsavedSave")}
          </Button>
        </>
      }
    >
      {pending && (
        <div className={styles.fields} data-testid="mzs-settings-unsaved">
          <p>{t("settings.unsavedConfirm")}</p>
          {saveError && <Alert type="error" showIcon message={saveError} data-testid="mzs-settings-save-error" />}
        </div>
      )}
    </ShellOverlay>
  );
};

type ModalProps = {
  projectId: number;
  onClose: () => void;
  onProjectSaved?: () => void;
  tab?: string;
  onTabChange?: (tab: SettingsTab) => void;
  returnFocus?: () => void;
};

export const ProjectSettingsModal = (props: ModalProps) => <ProjectSettingsDialog key={props.projectId} {...props} />;

const ProjectSettingsDialog = ({ returnFocus, ...options }: ModalProps) => {
  const { t } = useI18n();
  const controller = useProjectSettingsController(options);
  const { detail, tab, save, saving, pending, requestClose } = controller;
  const canClose = !saving && !pending;
  const focusOnClose = useRef(returnFocus);
  focusOnClose.current = returnFocus;
  useEffect(
    () => () => {
      requestAnimationFrame(() => focusOnClose.current?.());
    },
    [],
  );

  return (
    <>
      <ShellOverlay
        open
        centered
        width={920}
        onCancel={canClose ? requestClose : undefined}
        keyboard={canClose}
        maskClosable={canClose}
        closable={canClose}
        title={detail ? t("settings.title", { name: detail.project.title }) : t("projects.settings")}
        footer={
          <>
            <Button onClick={requestClose} disabled={!canClose} data-testid="mzs-settings-close">
              {t("settings.close")}
            </Button>
            {detail && tab !== "danger" && (
              <Button
                type="primary"
                onClick={() => void save()}
                loading={saving}
                disabled={!!pending}
                data-testid={`mzs-settings-${tab}-save`}
              >
                {t("common.save")}
              </Button>
            )}
          </>
        }
      >
        <div data-testid="mzs-project-settings-page">
          <div data-testid="mzs-project-settings">
            <ProjectSettingsContent controller={controller} />
          </div>
        </div>
      </ShellOverlay>
      <ProjectSettingsUnsavedDialog controller={controller} />
    </>
  );
};
