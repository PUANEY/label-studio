import { Alert, Flex, InputNumber, Radio, Select, Switch, Typography } from "../../ui/antd";
import { useId } from "react";
import { useI18n } from "../../i18n";
import type { ModelEndpoint, PrelabelPolicyWrite, PrelabelTrigger } from "../../types";

const TRIGGERS = ["import_sync", "manual", "on_open"] as const;

type PolicyModel = Pick<ModelEndpoint, "id" | "name"> & Partial<Pick<ModelEndpoint, "enabled">>;

export interface PrelabelPolicyDraft extends PrelabelPolicyWrite {
  model_id: number | null;
}

interface PrelabelPolicySectionProps {
  value: PrelabelPolicyDraft;
  onChange: (value: PrelabelPolicyDraft) => void;
  models: readonly PolicyModel[];
  loading?: boolean;
  disabled?: boolean;
  canBindModel?: boolean;
  canAutoAccept?: boolean;
  enableBlockedReason?: string;
}

export const PrelabelPolicySection = ({
  value,
  onChange,
  models,
  loading,
  disabled,
  canBindModel = true,
  canAutoAccept = false,
  enableBlockedReason,
}: PrelabelPolicySectionProps) => {
  const { t, isZh } = useI18n();
  const id = `mzs-policy-${useId().replace(/[^\w-]/g, "")}`;
  const update = (patch: Partial<PrelabelPolicyDraft>) => onChange({ ...value, ...patch });
  const options = models.map((model) => ({ value: model.id, label: model.name, disabled: model.enabled === false }));
  if (value.model_id !== null && !options.some((model) => model.value === value.model_id)) {
    options.push({ value: value.model_id, label: `#${value.model_id}`, disabled: true });
  }
  const acceptLabel = isZh ? "自动采纳阈值" : "Auto-accept threshold";
  const invalidThresholds = value.accept_threshold < value.display_threshold;

  return (
    <Flex vertical gap={16} data-testid="mzs-prelabel-policy-section">
      <Flex justify="space-between" align="start" gap={16}>
        <Flex vertical gap={4}>
          <Typography.Text strong>{t("create.prelabel.enable")}</Typography.Text>
          <Typography.Text type="secondary">{t("create.prelabel.enableHint")}</Typography.Text>
        </Flex>
        <Switch
          aria-label={t("create.prelabel.enable")}
          disabled={disabled || (!!enableBlockedReason && !value.enabled)}
          checked={value.enabled}
          onChange={(enabled) => update({ enabled })}
        />
      </Flex>
      {enableBlockedReason && <Alert type="warning" showIcon message={enableBlockedReason} />}
      <Flex vertical gap={8}>
        <label htmlFor={`${id}-model`}>{t("create.prelabel.model")}</label>
        <Select
          id={`${id}-model`}
          value={value.model_id ?? undefined}
          options={options}
          loading={loading}
          disabled={disabled || loading || !canBindModel}
          allowClear
          showSearch
          optionFilterProp="label"
          placeholder={t("create.prelabel.modelPlaceholder")}
          onChange={(model_id) => update({ model_id: model_id ?? null })}
        />
        {!loading && value.enabled && value.model_id === null && (
          <Alert
            type="warning"
            showIcon
            message={
              options.some((model) => !model.disabled)
                ? t("create.prelabel.modelPlaceholder")
                : t("settings.prelabel.noModel")
            }
          />
        )}
      </Flex>
      <Flex vertical gap={8}>
        <Typography.Text strong>{t("create.prelabel.trigger")}</Typography.Text>
        <Radio.Group
          aria-label={t("create.prelabel.trigger")}
          name={`${id}-trigger`}
          value={value.trigger}
          disabled={disabled}
          onChange={(event) => update({ trigger: event.target.value as PrelabelTrigger })}
        >
          <Flex vertical gap={8}>
            {TRIGGERS.map((trigger) => (
              <Radio key={trigger} value={trigger}>
                <Flex vertical>
                  <span>{t(`create.prelabel.trigger.${trigger}`)}</span>
                  <Typography.Text type="secondary">{t(`create.prelabel.trigger.${trigger}.hint`)}</Typography.Text>
                </Flex>
              </Radio>
            ))}
          </Flex>
        </Radio.Group>
      </Flex>
      <Flex wrap="wrap" gap={16}>
        <Flex vertical gap={8}>
          <label htmlFor={`${id}-display`}>{t("create.prelabel.display")}</label>
          <InputNumber
            id={`${id}-display`}
            aria-label={t("create.prelabel.display")}
            data-testid="mzs-settings-display-threshold"
            min={0}
            max={1}
            step={0.05}
            value={value.display_threshold}
            disabled={disabled}
            onChange={(display_threshold) => {
              if (display_threshold !== null) update({ display_threshold });
            }}
          />
        </Flex>
        <Flex vertical gap={8}>
          <label htmlFor={`${id}-accept`}>{acceptLabel}</label>
          <InputNumber
            id={`${id}-accept`}
            aria-label={acceptLabel}
            min={0}
            max={1}
            step={0.05}
            value={value.accept_threshold}
            status={invalidThresholds ? "error" : undefined}
            disabled={disabled}
            onChange={(accept_threshold) => {
              if (accept_threshold !== null) update({ accept_threshold });
            }}
          />
        </Flex>
      </Flex>
      {invalidThresholds && (
        <Alert
          type="error"
          showIcon
          message={
            isZh
              ? "自动采纳阈值不得低于显示阈值。"
              : "The auto-accept threshold must be at least the display threshold."
          }
        />
      )}
      <Flex justify="space-between" align="center" gap={16}>
        <Typography.Text>{t("create.prelabel.autoAccept")}</Typography.Text>
        <Switch
          aria-label={t("create.prelabel.autoAccept")}
          disabled={disabled || !canAutoAccept}
          checked={value.auto_accept}
          onChange={(auto_accept) => update({ auto_accept })}
        />
      </Flex>
    </Flex>
  );
};
