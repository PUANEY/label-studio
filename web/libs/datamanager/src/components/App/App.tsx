import { observer, Provider } from "mobx-react";
import React, { useEffect, useRef, useState } from "react";
import clsx from "clsx";
import { SDKProvider } from "../../providers/SDKProvider";
import { cn } from "../../utils/bem";
import { t } from "../../i18n";
import { DataManager } from "../DataManager/DataManager";
import { Labeling } from "../Label/Label";
import { StoreDialogs, type StoreDialogsProps } from "./StoreDialogs";
import "./App.prefix.css";
import { QueryClientProvider } from "@tanstack/react-query";
import { queryClient } from "@humansignal/core/lib/utils/query-client";
import { AuthProvider } from "@humansignal/core/providers/AuthProvider";

const LOADER_SHOW_DELAY = 120;
const LOADER_MIN_DURATION = 320;
const LOADER_ANIMATION_LIMIT = 8_000;

export const AppLoader: React.FC<{ active: boolean }> = ({ active }) => {
  const [visible, setVisible] = useState(false);
  const [longRunning, setLongRunning] = useState(false);
  const shownAt = useRef<number | null>(null);

  useEffect(() => {
    let showTimer: number | undefined;
    let hideTimer: number | undefined;
    let longTimer: number | undefined;

    if (active) {
      if (!visible) {
        showTimer = window.setTimeout(() => {
          shownAt.current = Date.now();
          setVisible(true);
        }, LOADER_SHOW_DELAY);
      }
      longTimer = window.setTimeout(() => setLongRunning(true), LOADER_ANIMATION_LIMIT);
    } else {
      setLongRunning(false);
      if (visible && shownAt.current !== null) {
        hideTimer = window.setTimeout(
          () => {
            shownAt.current = null;
            setVisible(false);
          },
          Math.max(0, LOADER_MIN_DURATION - (Date.now() - shownAt.current)),
        );
      } else {
        setVisible(false);
      }
    }

    return () => {
      if (showTimer !== undefined) window.clearTimeout(showTimer);
      if (hideTimer !== undefined) window.clearTimeout(hideTimer);
      if (longTimer !== undefined) window.clearTimeout(longTimer);
    };
  }, [active, visible]);

  if (!visible) return null;

  return (
    <div className={cn("app-loader").mod({ settled: longRunning }).toClassName()} role="status" aria-live="polite">
      <span className={cn("app-loader").elem("orbit").toClassName()} aria-hidden="true">
        <span />
        <span />
      </span>
      <span className={cn("app-loader").elem("label").toClassName()}>
        {t(longRunning ? "dm.app.loading_long" : "dm.app.loading")}
      </span>
    </div>
  );
};

interface ErrorBoundaryProps {
  children: React.ReactNode;
}

interface ErrorBoundaryState {
  error: Error | null;
}

class ErrorBoundary extends React.Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = {
    error: null,
  };

  componentDidCatch(error: Error): void {
    this.setState({ error });
  }

  render(): React.ReactNode {
    return this.state.error ? <div className="error">{this.state.error.toString()}</div> : this.props.children;
  }
}

interface AppComponentProps {
  app: StoreDialogsProps["store"] & {
    SDK: {
      mode: string;
    };
    crashed: boolean;
    loading: boolean;
    isLabeling: boolean;
  };
}

/**
 * Main Component
 */
const AppComponent: React.FC<AppComponentProps> = ({ app }) => {
  const rootCN = cn("root");
  const rootClassName = rootCN.mod({ mode: app.SDK.mode }).toClassName();

  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <Provider store={app}>
            <SDKProvider sdk={app.SDK}>
              <div className={rootClassName}>
                {app.crashed ? (
                  <div className={clsx(rootCN.toClassName(), rootClassName)}>
                    <span className={rootCN.elem("header").toClassName()}>{t("dm.system.oops")}</span>
                    <span className={rootCN.elem("description").toClassName()}>{t("dm.system.project_missing")}</span>
                  </div>
                ) : (
                  <>
                    {app.loading ? null : app.isLabeling ? <Labeling /> : <DataManager />}
                    <AppLoader active={app.loading} />
                  </>
                )}
                <div className={cn("offscreen").toClassName()} />
              </div>
              <StoreDialogs store={app} />
            </SDKProvider>
          </Provider>
        </AuthProvider>
      </QueryClientProvider>
    </ErrorBoundary>
  );
};

export const App = observer(AppComponent);
