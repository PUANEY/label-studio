import projectColors from "../../../config/project-colors.json";

/**
 * Colour names are keyed by the preset's stable id (`name` in project-colors.json),
 * never by array position, so reordering the palette cannot swap labels.
 */
const COLOR_LABELS_BY_ID: Record<string, { zh: string; en: string }> = {
  Neutral: { zh: "白色", en: "White" },
  Persimmon: { zh: "红色", en: "Red" },
  Canteloupe: { zh: "橙色", en: "Orange" },
  Mango: { zh: "黄色", en: "Yellow" },
  Kiwi: { zh: "绿色", en: "Green" },
  Kale: { zh: "青色", en: "Cyan" },
  Blueberry: { zh: "蓝色", en: "Blue" },
  Fig: { zh: "紫色", en: "Purple" },
};

/** The eight project colours shared by creation, settings, lists and mock fixtures. */
export const PROJECT_COLOR_PRESETS = projectColors.map((preset) => {
  const value = preset.value.toUpperCase();
  const labels = COLOR_LABELS_BY_ID[preset.name];
  return {
    value,
    name: preset.name,
    labelZh: labels?.zh ?? preset.name,
    labelEn: labels?.en ?? preset.name,
  };
});
