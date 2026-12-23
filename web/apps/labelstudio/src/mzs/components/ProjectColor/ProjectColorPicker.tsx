import { type CSSProperties, type ChangeEvent, useEffect, useId, useState } from "react";
import { useI18n } from "../../i18n";
import { useTheme } from "../../theme";
import { Button, CheckOutlined } from "../../ui/antd";
import { PROJECT_COLOR_PRESETS } from "./project-color-presets";
import styles from "./ProjectColorPicker.module.css";

export { PROJECT_COLOR_PRESETS } from "./project-color-presets";

const HEX_COLOR = /^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$/;

const CHECK_RGB = {
  dark: [31, 31, 31],
  light: [255, 255, 255],
} as const;

type Rgb = readonly [number, number, number];

/** Fallbacks match --color-neutral-surface-raw from the light/dark token files. */
const THEME_SURFACE: Record<"light" | "dark", Rgb> = {
  light: [249, 248, 246],
  dark: [30, 29, 26],
};

export const normalizeProjectColor = (value: string | null | undefined) => {
  if (!value) return null;
  const normalized = value.trim().toUpperCase();
  return HEX_COLOR.test(normalized) ? normalized : null;
};

const parseHexColor = (hex: string): { rgb: Rgb; alpha: number } | null => {
  const normalized = normalizeProjectColor(hex);
  if (!normalized) return null;
  return {
    rgb: [
      Number.parseInt(normalized.slice(1, 3), 16),
      Number.parseInt(normalized.slice(3, 5), 16),
      Number.parseInt(normalized.slice(5, 7), 16),
    ],
    alpha: normalized.length === 9 ? Number.parseInt(normalized.slice(7, 9), 16) / 255 : 1,
  };
};

const luminance = ([red, green, blue]: Rgb) => {
  const channels = [red, green, blue].map((channel) => {
    const value = channel / 255;
    return value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
};

const contrastRatio = (a: Rgb, b: Rgb) => {
  const la = luminance(a);
  const lb = luminance(b);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
};

const compositeOver = (hex: string, background: Rgb): Rgb => {
  const parsed = parseHexColor(hex);
  if (!parsed) return background;
  const [red, green, blue] = background;
  const [foregroundRed, foregroundGreen, foregroundBlue] = parsed.rgb;
  const blend = (foreground: number, backdrop: number) =>
    Math.round(foreground * parsed.alpha + backdrop * (1 - parsed.alpha));
  return [blend(foregroundRed, red), blend(foregroundGreen, green), blend(foregroundBlue, blue)];
};

/** Pick the higher-contrast check colour after alpha is composited over the theme surface. */
export const getProjectColorCheckTone = (hex: string, surface: Rgb): "dark" | "light" => {
  const background = compositeOver(hex, surface);
  const dark = contrastRatio(background, CHECK_RGB.dark);
  const light = contrastRatio(background, CHECK_RGB.light);
  return dark >= light ? "dark" : "light";
};

const readSurfaceRgb = (theme: "light" | "dark"): Rgb => {
  if (typeof document === "undefined") return THEME_SURFACE[theme];
  const raw = window.getComputedStyle(document.documentElement).getPropertyValue("--color-neutral-surface-raw").trim();
  const parts = /^(\d{1,3})\s+(\d{1,3})\s+(\d{1,3})$/.exec(raw);
  return parts ? [Number(parts[1]), Number(parts[2]), Number(parts[3])] : THEME_SURFACE[theme];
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
  const { resolved: theme } = useTheme();
  const generatedId = useId();
  const groupName = `project-color-${generatedId.replace(/:/g, "")}`;
  const current = normalizeProjectColor(value);
  const isCustom = current !== null && !PROJECT_COLOR_PRESETS.some((preset) => preset.value === current);
  const customLabel = t("settings.general.color.custom");
  const customInputValue = (current ?? "#FFFFFF").slice(0, 7).toLowerCase();
  const [customDraft, setCustomDraft] = useState(customInputValue);
  const surface = readSurfaceRgb(theme);

  useEffect(() => {
    setCustomDraft(customInputValue);
  }, [customInputValue]);

  const handleCustomChange = (event: ChangeEvent<HTMLInputElement>) => {
    const next = event.target.value.toLowerCase();
    setCustomDraft(next);
    onChange(next.toUpperCase());
  };

  const applyCustom = () => {
    if (!disabled) onChange(customDraft.toUpperCase());
  };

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
                data-tone={getProjectColorCheckTone(preset.value, surface)}
                style={{ "--swatch": preset.value } as CSSProperties}
              >
                {checked && <CheckOutlined aria-hidden="true" />}
              </span>
            </label>
          );
        })}
      </div>

      <div className={styles.custom}>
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
            value={customDraft}
            disabled={disabled}
            aria-label={customLabel}
            onChange={handleCustomChange}
          />
          <span
            className={styles.dot}
            data-tone={isCustom && current ? getProjectColorCheckTone(current, surface) : undefined}
            data-custom={isCustom ? undefined : "idle"}
            style={isCustom && current ? ({ "--swatch": current } as CSSProperties) : undefined}
          >
            {isCustom && <CheckOutlined aria-hidden="true" />}
          </span>
        </label>
        <Button
          type="link"
          size="small"
          className={styles.apply}
          disabled={disabled}
          onClick={applyCustom}
          aria-label={t("settings.general.color.applyCustom")}
          title={t("settings.general.color.applyCustom")}
          data-testid="mzs-project-color-custom-apply"
        >
          {t("settings.general.color.apply")}
        </Button>
      </div>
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
