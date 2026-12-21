import { SegmentedControl } from "@humansignal/ui";
import { useI18n } from "../../../i18n";

export type ViewMode = "code" | "interactive";

interface ViewToggleProps {
  /** Current view mode (code or interactive) */
  view: ViewMode;
  /** Callback when view mode changes */
  onViewChange: (view: ViewMode) => void;
  /** Additional CSS class */
  className?: string;
}

/**
 * ViewToggle - Controls for switching between Code and Interactive view modes
 */
export const ViewToggle = ({ view, onViewChange, className }: ViewToggleProps) => {
  const { t } = useI18n();
  return (
    <SegmentedControl
      size="small"
      className={className}
      aria-label="View mode"
      selectedOption={view}
      onChange={(newValue) => onViewChange(newValue as ViewMode)}
      options={[
        { value: "interactive", label: t("dm.tasks.view_mode_interactive") },
        { value: "code", label: t("dm.tasks.view_mode_code") },
      ]}
    />
  );
};
