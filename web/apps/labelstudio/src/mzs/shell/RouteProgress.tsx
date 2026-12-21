/**
 * 加载过渡：路由切换或定开域请求进行中时显示顶部进度条。
 */

import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { useIsFetching } from "@tanstack/react-query";
import { useI18n } from "../i18n";

export const RouteProgress = () => {
  const { t } = useI18n();
  const location = useLocation();
  const fetching = useIsFetching({ queryKey: ["mzs"] });
  const [routing, setRouting] = useState(false);

  useEffect(() => {
    setRouting(true);
    const timer = window.setTimeout(() => setRouting(false), 250);
    return () => window.clearTimeout(timer);
  }, [location.pathname]);

  const visible = routing || fetching > 0;

  return (
    <div
      role="progressbar"
      aria-label={t("shell.routeProgress")}
      aria-hidden={!visible}
      data-testid="mzs-route-progress"
      className={`fixed inset-x-0 top-0 z-50 h-0.5 pointer-events-none transition-opacity duration-150 ${
        visible ? "opacity-100" : "opacity-0"
      }`}
    >
      <div className="h-full w-full bg-[var(--mzs-brand)] animate-pulse" />
    </div>
  );
};
