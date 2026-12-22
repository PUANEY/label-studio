import { useCallback } from "react";
import { useI18n } from "@humansignal/core/lib/i18n";

/** Copy for the native settings pages follows the same locale as the MZS shell. */
export const useSettingsCopy = () => {
  const { isZh } = useI18n();
  return useCallback(<En, Zh>(en: En, zh: Zh): En | Zh => (isZh ? zh : en), [isZh]);
};
