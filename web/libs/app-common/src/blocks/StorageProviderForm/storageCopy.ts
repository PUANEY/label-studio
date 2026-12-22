import { useCallback } from "react";
import { useI18n } from "@humansignal/core/lib/i18n";

export const useStorageCopy = () => {
  const { isZh } = useI18n();
  return useCallback(<En, Zh>(en: En, zh: Zh): En | Zh => (isZh ? zh : en), [isZh]);
};
