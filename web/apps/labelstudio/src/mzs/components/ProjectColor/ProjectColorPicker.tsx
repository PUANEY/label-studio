import type { CSSProperties } from "react";
import projectColors from "../../../config/project-colors.json";
import { useI18n } from "../../i18n";
import { CheckOutlined } from "../../ui/antd";
import styles from "./ProjectColorPicker.module.css";

const HEX_COLOR = /^#[0-9a-fA-F]{6}$/;

const COLOR_LABELS = [
  { zh: "白色", en: "White" },
  { zh: "红色", en: "Red" },
  { zh: "橙色", en: "Orange" },
  { zh: "黄色", en: "Yellow" },
  { zh: "绿色", en: "Green" },
  { zh: "青色", en: "Cyan" },
  { zh: "蓝色", en: "Blue" },
  { zh: "紫色", en: "Purple" },
] as const;

/** The eight project colours shared by creation, settings and project lists. */
export const PROJECT_COLOR_PRESETS = projectColors.map((preset, index) => ({
  value: preset.value.toUpperCase(),
  name: preset.name,
  labelZh: COLOR_LABELS[index]?.zh ?? preset.name,
  labelEn: COLOR_LABELS[index]?.en ?? preset.name,
}));

export const normalizeProjectColor = (value: string | null | undefined) => {
  if (!value) return null;
  const normalized = value.trim().toUpperCase();
  return HEX_COLOR.test(normalized) ? normalized : null;
};

const luminance = (hex: string) => {
  const channels = [1, 3, 5].map((index) => {
    const channel = Number.parseInt(hex.slice(index, index + 2), 16) / 255;
    return channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
};

const contrastTone = (hex: string) => (luminance(hex) > 0.45 ? "dark" : "light");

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
  const { isZh } = useI18n();
  const current = normalizeProjectColor(value);

  return (
    <div
      role="radiogroup"
      aria-label={ariaLabel}
      aria-labelledby={ariaLabelledBy}
      className={styles.group}
      data-testid="mzs-project-color-picker"
    >
      {PROJECT_COLOR_PRESETS.map((preset) => {
        const checked = current === preset.value;
        const label = isZh ? preset.labelZh : preset.labelEn;
        return (
          <button
            key={preset.value}
            type="button"
            role="radio"
            aria-checked={checked}
            aria-label={label}
            title={label}
            disabled={disabled}
            data-checked={checked || undefined}
            data-color={preset.value}
            className={styles.swatch}
            onClick={() => onChange(preset.value)}
          >
            <span
              className={styles.dot}
              data-tone={contrastTone(preset.value)}
              style={{ "--swatch": preset.value } as CSSProperties}
            >
              {checked && <CheckOutlined aria-hidden="true" />}
            </span>
          </button>
        );
      })}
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
