/**
 * 加载过渡：路由切换或定开域请求进行中时显示顶部进度条。
 */

import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { useIsFetching } from "@tanstack/react-query";
import { useI18n } from "../i18n";
import styles from "./RouteProgress.module.css";

const SHOW_DELAY = 120;
const ROUTE_SETTLE_DELAY = 280;

export const RouteProgress = () => {
  const { t } = useI18n();
  const location = useLocation();
  const fetching = useIsFetching({ queryKey: ["mzs"] });
  const [routing, setRouting] = useState(false);
  const [shown, setShown] = useState(false);
  const previousPath = useRef(location.pathname);

  useEffect(() => {
    if (previousPath.current === location.pathname) return;
    previousPath.current = location.pathname;
    setRouting(true);
    const timer = window.setTimeout(() => setRouting(false), ROUTE_SETTLE_DELAY);
    return () => window.clearTimeout(timer);
  }, [location.pathname]);

  const busy = routing || fetching > 0;

  useEffect(() => {
    if (!busy) {
      setShown(false);
      return;
    }

    const timer = window.setTimeout(() => setShown(true), SHOW_DELAY);
    return () => window.clearTimeout(timer);
  }, [busy]);

  return (
    <div
      role="status"
      aria-live="polite"
      aria-hidden={!shown}
      data-testid="mzs-route-progress"
      data-state={shown ? "visible" : "hidden"}
      className={`${styles.progress} ${shown ? styles.visible : ""}`}
    >
      <span className="sr-only">{t("shell.routeProgress")}</span>
      <span className={styles.indicator} aria-hidden="true" />
    </div>
  );
};
