import { Button } from "@humansignal/ui";
import type { StepKind } from "../schemas";
import type { StorageTarget } from "../values";
import { useStorageCopy } from "../storageCopy";

/** What a footer button asks the form to do once its values are valid. */
export type WizardIntent = "next" | "test" | "preview" | "save" | "saveSync";

interface FormFooterProps {
  step: StepKind;
  isFirstStep: boolean;
  isLastStep: boolean;
  isEditMode: boolean;
  target: StorageTarget;
  connectionChecked: boolean;
  previewLoaded: boolean;
  /** The intent being carried out, while the form waits for its request. */
  running: WizardIntent | null;
  isProviderDisabled?: boolean;
  onPrevious: () => void;
  onIntent: (intent: WizardIntent) => void;
}

/** The wizard's actions: back, the step's own check (test the connection, load the preview) and forward or save. */
export const FormFooter = ({
  step,
  isFirstStep,
  isLastStep,
  isEditMode,
  target,
  connectionChecked,
  previewLoaded,
  running,
  isProviderDisabled = false,
  onPrevious,
  onIntent,
}: FormFooterProps) => {
  const copy = useStorageCopy();
  const busy = running !== null;
  const savesAndSyncs = target !== "export";
  const forward: WizardIntent = isLastStep ? (savesAndSyncs ? "saveSync" : "save") : "next";
  // A new storage must prove its connection before going on; a stored one already did.
  const needsConnection = step === "connection" && !isEditMode && !connectionChecked;
  const providerUnavailable = step === "provider" && isProviderDisabled;

  return (
    <div className="flex items-center justify-between">
      <Button type="button" variant="neutral" look="outlined" onClick={onPrevious} disabled={isFirstStep || busy}>
        {copy("Previous", "上一步")}{" "}
      </Button>

      <div className="flex items-center gap-tight">
        {step === "connection" && (
          <Button
            type="button"
            waiting={running === "test"}
            disabled={busy && running !== "test"}
            onClick={() => onIntent("test")}
            // The step's own check is secondary to going forward: outlined, and positive once it has passed.
            look="outlined"
            variant={connectionChecked ? "positive" : "primary"}
          >
            {connectionChecked ? copy("Connection Verified", "连接已验证") : copy("Test Connection", "测试连接")}
          </Button>
        )}

        {step === "preview" && (
          <Button
            type="button"
            waiting={running === "preview"}
            disabled={previewLoaded || (busy && running !== "preview")}
            onClick={() => onIntent("preview")}
            look="outlined"
          >
            {previewLoaded ? copy("✓ Preview Loaded", "✓ 预览已加载") : copy("Load Preview", "加载预览")}
          </Button>
        )}

        <Button
          type="button"
          onClick={() => onIntent(forward)}
          waiting={isLastStep && running === forward}
          disabled={needsConnection || providerUnavailable || (busy && running !== forward)}
          look={isLastStep && savesAndSyncs ? "outlined" : undefined}
          tooltip={
            needsConnection
              ? copy("Test connection before continuing", "继续前请先测试连接")
              : providerUnavailable
                ? copy("This provider is not available in the current version", "当前版本不支持此存储服务商")
                : undefined
          }
        >
          {isLastStep
            ? savesAndSyncs
              ? copy("Save & Sync", "保存并同步")
              : copy("Save", "保存")
            : copy("Next", "下一步")}
        </Button>

        {isLastStep && savesAndSyncs && (
          <Button
            type="button"
            onClick={() => onIntent("save")}
            waiting={running === "save"}
            disabled={busy && running !== "save"}
          >
            {copy("Save", "保存")}{" "}
          </Button>
        )}
      </div>
    </div>
  );
};
