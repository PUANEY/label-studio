import { type PropsWithChildren, useCallback, useEffect, forwardRef, useState } from "react";
import {
  ApiProvider as CoreApiProvider,
  createApiInstance,
  type ApiContextType,
  type FormattedError,
} from "@humansignal/core";
import type { ApiResponse } from "@humansignal/core/lib/api-proxy/types";
import { StepUpProvider } from "@humansignal/app-common/components/step-up/step-up-provider";
import { ErrorDialog, type ErrorDialogContent } from "../components/Error/ErrorDialog";
import { API_CONFIG } from "../config/ApiConfig";
import { absoluteURL, isDefined } from "../utils/helpers";
import { ToastType, useToast } from "@humansignal/ui";
import { statusToErrorCode, translateErrorCode } from "@humansignal/core/lib/i18n/errors";
import { t, useI18n } from "../mzs/i18n";
import { captureException } from "../config/Sentry";

// Duration for toast errors
export const API_ERROR_TOAST_DURATION = 10000;

// Initialize API instance with Label Studio configuration
const apiInstance = createApiInstance({
  ...API_CONFIG,
  onRequestFinished(res) {
    if (res.status === 401) {
      location.href = "/";
    }
  },
});

// Export API instance for backward compatibility
export const API = apiInstance;

// Re-export useAPI and ApiContext from core for convenience
export { useAPI, ApiContext } from "@humansignal/core";

export type ApiEndpoints = keyof typeof API.methods;

let apiLocked = false;

type ApiDialogError = {
  details: FormattedError;
  isRuntime: boolean;
  isUnhandled: boolean;
  errorId?: string;
};

/** What the error dialog shows for an API error, and whether the user can close it. */
const apiErrorDialog = (
  apiError: ApiDialogError | null,
  t: ReturnType<typeof useI18n>["t"],
): { error: ErrorDialogContent | null; closable: boolean } => {
  if (!apiError) return { error: null, closable: true };
  const { details, isRuntime, isUnhandled, errorId } = apiError;
  const { isShutdown, title, message, stacktrace, ...formattedError } = details;
  if (isShutdown) {
    return {
      error: { possum: false, title: t("system.connectionRefused"), message: t("system.serverNotResponding") },
      closable: false,
    };
  }
  return {
    error: {
      ...formattedError,
      title: isRuntime ? t("system.runtimeError") : title,
      message: isUnhandled ? t("system.internalServerError") : message,
      errorId,
    },
    closable: true,
  };
};

/**
 * Label Studio application-specific ApiProvider.
 * Wraps the core ApiProvider with Label Studio-specific error handling.
 */
export const ApiProvider = forwardRef<ApiContextType, PropsWithChildren<Record<string, never>>>(({ children }, ref) => {
  const toast = useToast();
  const { t: translate } = useI18n();
  const [apiError, setApiError] = useState<ApiDialogError | null>(null);
  const errorDialog = apiErrorDialog(apiError, translate);

  /**
   * Handles errors with Label Studio-specific logic including:
   * - Toast notifications for 4xx errors
   * - Modal errors for validation errors
   * - Sentry logging for server errors
   */
  const handleError = useCallback(
    (errorDetails: FormattedError, result: ApiResponse) => {
      const status = result.$meta?.status;
      const is4xx = status?.toString().startsWith("4");
      const containsValidationErrors =
        isDefined(result.response?.validation_errors) && Object.keys(result.response.validation_errors).length > 0;

      // Log to Sentry for non-4xx or errors with stacktraces
      if ((!is4xx || result.response?.exc_info) && result.error) {
        captureException(new Error(result.error), {
          extra: {
            status,
            server_stacktrace: result.response?.exc_info,
            server_version: result.response?.version,
          },
        });
      }

      // Show toast for 4xx without validation errors
      if (is4xx && !containsValidationErrors) {
        // 优先按稳定 code 翻译；旧接口没有 code 时按状态映射，技术信息保留在括号里。
        const responseCode = (result.response as { error?: { code?: string } } | undefined)?.error?.code;
        const code = responseCode ?? statusToErrorCode(Number(status));
        const localized = translateErrorCode(code, errorDetails.title);
        toast?.show({
          message: `${localized}（${errorDetails.message}）`,
          type: ToastType.error,
          duration: API_ERROR_TOAST_DURATION,
        });
      } else {
        // Show modal for validation errors or non-4xx
        // One error dialog at a time: the first stays until the user closes it
        const isUnhandled = (status ?? result.status) === 500 && result.response?.detail_code === "UNHANDLED_ERROR";
        const errorId = result.response?.id;
        setApiError(
          (current) =>
            current ?? {
              details: errorDetails,
              isRuntime: Boolean(result.error),
              isUnhandled,
              errorId: isUnhandled && typeof errorId === "string" ? errorId : undefined,
            },
        );
      }
    },
    [toast],
  );

  /**
   * Handles fatal errors like 401 and 404.
   */
  const handleFatalError = useCallback((_errorDetails: FormattedError, result: ApiResponse) => {
    if (apiLocked) return;

    const status = result.$meta?.status;

    // Handle 401 redirects
    if (status === 401) {
      apiLocked = true;
      location.href = absoluteURL("/");
      return;
    }

    // Handle 404 redirects with improved error messages
    if (status === 404) {
      apiLocked = true;
      let redirectUrl = absoluteURL("/");

      if (location.pathname.startsWith("/projects")) {
        redirectUrl = absoluteURL("/projects");
      }

      sessionStorage.setItem("redirectMessage", t("system.notFoundRedirect"));
      location.href = redirectUrl;
    }
  }, []);

  // Check for redirect messages on mount
  useEffect(() => {
    const redirectMessage = sessionStorage.getItem("redirectMessage");
    if (redirectMessage) {
      toast?.show({
        message: redirectMessage,
        type: ToastType.error,
        duration: API_ERROR_TOAST_DURATION,
      });
      sessionStorage.removeItem("redirectMessage");
    }
  }, [toast]);

  return (
    <CoreApiProvider ref={ref} onError={handleError} onFatalError={handleFatalError}>
      <StepUpProvider>{children}</StepUpProvider>
      <ErrorDialog
        error={errorDialog.error}
        onClose={errorDialog.closable ? () => setApiError(null) : undefined}
        dataTestId="api-error-dialog"
      />
    </CoreApiProvider>
  );
});

ApiProvider.displayName = "ApiProvider";
