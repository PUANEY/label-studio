/**
 * 开始智能预标注（对照截图 07）：选范围 → 预览影响 → 立即开始。
 *
 * 范围口径来自契约：默认「仅未标注且无预测」；selected 只收明确勾选的 ID；
 * 覆盖只影响该模型的预测，不动正式标注。M1 未启用预标注时提交会被服务端以 409 PRELABEL_DISABLED 拒绝。
 */

import { useEffect, useState } from "react";
import { Button, ModalWindow, Radio, RadioGroup, Spinner, Toggle, useToast, ToastType } from "@humansignal/ui";
import {
  usePrelabelPolicy,
  usePrelabelPreview,
  useSubmitPrelabel,
  type PrelabelPreviewResult,
  type PrelabelScope,
} from "../../api/hooks";
import { useErrorMessage } from "../../components/StateViews";
import { useI18n, type I18nKey } from "../../i18n";

const SCOPES: PrelabelScope[] = ["unlabeled_without_prediction", "selected", "unlabeled", "all"];

interface PrelabelTriggerModalProps {
  projectId: number;
  projectTitle: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** 数据管理里已勾选的任务 ID；未勾选时为 undefined。 */
  selectedTaskIds?: number[];
  onSubmitted?: (jobId: string) => void;
}

export const PrelabelTriggerModal = ({
  projectId,
  projectTitle,
  open,
  onOpenChange,
  selectedTaskIds,
  onSubmitted,
}: PrelabelTriggerModalProps) => {
  const { t } = useI18n();
  const toast = useToast();
  const errorMessage = useErrorMessage();
  const policyQuery = usePrelabelPolicy(projectId, { enabled: open });
  const preview = usePrelabelPreview();
  const submit = useSubmitPrelabel();

  const [scope, setScope] = useState<PrelabelScope>("unlabeled_without_prediction");
  const [overwrite, setOverwrite] = useState(false);
  const [counts, setCounts] = useState<PrelabelPreviewResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const policy = policyQuery.data;
  const selectedIds = scope === "selected" ? selectedTaskIds : undefined;
  const selectedEmpty = scope === "selected" && (!selectedIds || selectedIds.length === 0);

  useEffect(() => {
    if (!open) return;
    setError(null);
    preview
      .mutateAsync({ id: projectId, scope, taskIds: selectedIds, overwrite })
      .then((result) => setCounts(result))
      .catch((previewError) => setError(errorMessage(previewError)));
    // 范围或覆盖开关变化时重新预览。
  }, [open, projectId, scope, overwrite, selectedIds?.length]);

  const start = async () => {
    if (!counts) return;
    setError(null);
    try {
      const job = await submit.mutateAsync({
        id: projectId,
        scope,
        taskIds: selectedIds,
        overwrite,
        policyVersion: counts.policy_version,
      });
      onSubmitted?.(job.id);
      toast?.show({ message: t("prelabel.accepted", { number: job.number }), type: ToastType.info });
      onOpenChange(false);
    } catch (submitError) {
      setError(errorMessage(submitError));
    }
  };

  return (
    <ModalWindow
      open={open}
      onOpenChange={onOpenChange}
      title={t("prelabel.title")}
      description={t("prelabel.description", { project: projectTitle })}
      size="medium"
      dataTestId="mzs-prelabel-modal"
      footer={
        <div className="flex justify-end gap-tight">
          <Button look="outlined" variant="neutral" onClick={() => onOpenChange(false)}>
            {t("common.cancel")}
          </Button>
          <Button
            onClick={start}
            disabled={!counts || selectedEmpty || policy?.enabled === false}
            waiting={submit.isPending}
            data-testid="mzs-prelabel-submit"
          >
            {t("prelabel.submit")}
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-wide">
        <div className="rounded-small border border-neutral-border-subtle p-tight flex flex-col gap-tightest text-sm">
          <div className="flex items-center justify-between gap-wide">
            <span className="text-neutral-content-subtle">{t("prelabel.model")}</span>
            <span className="font-medium">{counts?.model_version ?? "—"}</span>
          </div>
          <div className="flex items-center justify-between gap-wide">
            <span className="text-neutral-content-subtle">{t("prelabel.policy")}</span>
            <span className="font-medium">
              {policy
                ? t("prelabel.policyValue", {
                    display: policy.display_threshold,
                    auto: t(policy.auto_accept ? "prelabel.autoOn" : "prelabel.autoOff"),
                  })
                : "—"}
            </span>
          </div>
          {counts && (
            <div className="flex flex-wrap gap-tight pt-tightest">
              {(
                [
                  ["total", counts.total],
                  ["unlabeled", counts.unlabeled],
                  ["unlabeled_without_prediction", counts.unlabeled_without_prediction],
                  ["selected", counts.selected],
                ] as const
              ).map(([key, value]) => (
                <span key={key} className="rounded-small bg-neutral-surface-inset px-tight py-tightest text-xs">
                  {t(`prelabel.count.${key}` as I18nKey)} {value}
                </span>
              ))}
            </div>
          )}
        </div>

        <div className="mzs-batch-scope flex flex-col">
          <span className="text-sm font-medium">{t("prelabel.scope")}</span>
          <RadioGroup
            name="mzs-prelabel-scope"
            value={scope}
            onValueChange={(value) => setScope(value as PrelabelScope)}
            disabled={preview.isPending}
          >
            {SCOPES.map((item) => (
              <Radio
                key={item}
                value={item}
                label={
                  <span className="flex items-center gap-tight">
                    <span>{t(`prelabel.scope.${item}` as I18nKey)}</span>
                    {counts && (
                      <span className="rounded-small bg-neutral-surface-inset px-tightest text-xs tabular-nums">
                        {item === "all"
                          ? counts.total
                          : item === "selected"
                            ? counts.selected
                            : item === "unlabeled"
                              ? counts.unlabeled
                              : counts.unlabeled_without_prediction}
                      </span>
                    )}
                  </span>
                }
                description={t(`prelabel.scope.${item}.hint` as I18nKey)}
                data-testid={`mzs-prelabel-scope-${item}`}
              />
            ))}
          </RadioGroup>
          {selectedEmpty && <span className="text-xs text-negative-content">{t("prelabel.selectedEmpty")}</span>}
        </div>

        <div className="flex items-start justify-between gap-wide rounded-small border border-neutral-border-subtle p-tight">
          <div className="flex flex-col gap-tightest">
            <span className="font-medium text-sm">{t("prelabel.overwrite")}</span>
            <span className="text-xs text-neutral-content-subtler">{t("prelabel.overwrite.hint")}</span>
          </div>
          <Toggle
            checked={overwrite}
            onChange={(event) => setOverwrite(event.target.checked)}
            aria-label={t("prelabel.overwrite")}
            data-testid="mzs-prelabel-overwrite"
          />
        </div>

        {policy?.enabled === false && (
          <p className="rounded-small bg-primary-background text-primary-content p-tight text-sm" role="note">
            {t("prelabel.disabled")}
          </p>
        )}

        {preview.isPending && (
          <div className="flex items-center gap-tight text-sm text-neutral-content-subtler" role="status">
            <Spinner size="small" />
            {t("common.loading")}
          </div>
        )}

        {error && (
          <p className="text-sm text-negative-content" role="alert" data-testid="mzs-prelabel-error">
            {error}
          </p>
        )}
      </div>
    </ModalWindow>
  );
};
