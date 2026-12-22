import { type CSSProperties, useId } from "react";
import { useI18n } from "../../i18n";
import { CheckOutlined } from "../../ui/antd";
import { PROJECT_COLOR_PRESETS } from "./project-color-presets";
import styles from "./ProjectColorPicker.module.css";

export { PROJECT_COLOR_PRESETS } from "./project-color-presets";

const HEX_COLOR = /^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$/;

const CHECK_FOREGROUND = {
  dark: "#1F1F1F",
  light: "#FFFFFF",
} as const;

export const normalizeProjectColor = (value: string | null | undefined) => {
  if (!value) return null;
  const normalized = value.trim().toUpperCase();
  return HEX_COLOR.test(normalized) ? normalized : null;
};

const luminance = (hex: string) => {
  const base = hex.slice(0, 7);
  const channels = [1, 3, 5].map((index) => {
    const channel = Number.parseInt(base.slice(index, index + 2), 16) / 255;
    return channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
};

const contrastRatio = (hex: string, foreground: string) => {
  const a = luminance(hex);
  const b = luminance(foreground);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
};

/** Pick whichever of the dark / light check colours has the higher contrast. */
const contrastTone = (hex: string): "dark" | "light" => {
  const dark = contrastRatio(hex, CHECK_FOREGROUND.dark);
  const light = contrastRatio(hex, CHECK_FOREGROUND.light);
  return dark >= light ? "dark" : "light";
};

export interface ProjectColorPickerProps {
  value?: string | null;
  onChange: (value: string) => void;
  disabled?: boolean;
  "aria-label"?: string;
  "aria-labelledby"?: string;
}

export const ProjectColorPicker = ({
  value,
  onChange,
  disabled = false,
  "aria-label": ariaLabel,
  "aria-labelledby": ariaLabelledBy,
}: ProjectColorPickerProps) => {
  const { t, isZh } = useI18n();
  const generatedId = useId();
  const groupName = `project-color-${generatedId.replace(/:/g, "")}`;
  const current = normalizeProjectColor(value);
  const isCustom = current !== null && !PROJECT_COLOR_PRESETS.some((preset) => preset.value === current);
  const customLabel = t("settings.general.color.custom");
  const customInputValue = (current ?? "#FFFFFF").slice(0, 7).toLowerCase();

  return (
    <div className={styles.picker} data-testid="mzs-project-color-picker">
      <div role="radiogroup" aria-label={ariaLabel} aria-labelledby={ariaLabelledBy} className={styles.group}>
        {PROJECT_COLOR_PRESETS.map((preset) => {
          const checked = current === preset.value;
          const label = isZh ? preset.labelZh : preset.labelEn;
          return (
            <label
              key={preset.value}
              className={styles.swatch}
              data-checked={checked || undefined}
              data-disabled={disabled || undefined}
              title={label}
            >
              <input
                type="radio"
                name={groupName}
                value={preset.value}
                checked={checked}
                disabled={disabled}
                className={styles.input}
                aria-label={label}
                onChange={() => onChange(preset.value)}
              />
              <span
                className={styles.dot}
                data-tone={contrastTone(preset.value)}
                style={{ "--swatch": preset.value } as CSSProperties}
              >
                {checked && <CheckOutlined aria-hidden="true" />}
              </span>
            </label>
          );
        })}
      </div>

      <label
        className={styles.swatch}
        data-checked={isCustom || undefined}
        data-disabled={disabled || undefined}
        data-color={isCustom ? current : undefined}
        data-testid="mzs-project-color-custom"
        title={customLabel}
      >
        <input
          type="color"
          className={styles.input}
          value={customInputValue}
          disabled={disabled}
          aria-label={customLabel}
          onChange={(event) => onChange(event.target.value.toUpperCase())}
        />
        <span
          className={styles.dot}
          data-tone={isCustom ? contrastTone(current) : undefined}
          data-custom={isCustom ? undefined : "idle"}
          style={isCustom ? ({ "--swatch": current } as CSSProperties) : undefined}
        >
          {isCustom && <CheckOutlined aria-hidden="true" />}
        </span>
      </label>
    </div>
  );
};

export const ProjectColorDot = ({ color }: { color?: string | null }) => {
  const normalized = normalizeProjectColor(color) ?? "#D9D9D9";
  return (
    <span
      aria-hidden="true"
      className={styles.listDot}
      data-color={normalized}
      data-testid="mzs-project-color-dot"
      style={{ "--swatch": normalized } as CSSProperties}
    />
  );
};
