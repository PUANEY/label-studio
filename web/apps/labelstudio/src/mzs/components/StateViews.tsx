/**
 * 页面级状态视图：加载 / 空态 / 失败态 / 无权限 / 未登录。
 * 错误文案按稳定 error.code 本地化，不解析服务端 message。
 */

import type { ReactNode } from "react";
import { Button, buttonVariant, EmptyState, Skeleton } from "@humansignal/ui";
import { LockKeyIcon, SignInIcon, TrayIcon, WarningCircleIcon } from "@phosphor-icons/react";
import { MzsApiError } from "../api/client";
import { translateErrorCode, useI18n } from "../i18n";

export const LoadingState = ({ rows = 4, className }: { rows?: number; className?: string }) => {
  const { t } = useI18n();
  return (
    <div className={`flex flex-col gap-tight p-wide ${className ?? ""}`} role="status" aria-live="polite">
      <span className="sr-only">{t("common.loading")}</span>
      {Array.from({ length: rows }).map((_, index) => (
        <Skeleton key={index} className="h-8 w-full" />
      ))}
    </div>
  );
};

export const EmptyStateBox = ({
  title,
  description,
  actions,
  icon,
}: {
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
  icon?: ReactNode;
}) => (
  <EmptyState
    size="medium"
    variant="neutral"
    icon={icon ?? <TrayIcon />}
    title={title}
    description={description ?? ""}
    actions={actions}
  />
);

export const NoPermissionState = ({ description }: { description?: ReactNode }) => {
  const { t } = useI18n();
  return (
    <EmptyState
      size="medium"
      variant="neutral"
      icon={<LockKeyIcon />}
      title={t("state.forbidden.title")}
      description={description ?? t("state.forbidden.description")}
      data-testid="mzs-no-permission"
    />
  );
};

export const UnauthenticatedState = () => {
  const { t } = useI18n();
  return (
    <EmptyState
      size="medium"
      variant="warning"
      icon={<SignInIcon />}
      title={t("state.unauthenticated.title")}
      description={t("state.unauthenticated.description")}
      actions={
        <a href="/user/login/" className={buttonVariant({ size: "medium" })} data-external>
          {t("state.relogin")}
        </a>
      }
      data-testid="mzs-unauthenticated"
    />
  );
};

/** 把请求错误映射成对应状态视图；403/401 走专用态，其余走失败态 + 重试。 */
export const ErrorState = ({ error, onRetry }: { error: unknown; onRetry?: () => void }) => {
  const { t } = useI18n();

  if (error instanceof MzsApiError && error.isForbidden) return <NoPermissionState />;
  if (error instanceof MzsApiError && error.isUnauthenticated) return <UnauthenticatedState />;

  const code = error instanceof MzsApiError ? error.code : undefined;
  const message = error instanceof Error ? error.message : String(error ?? "");
  const detail = translateErrorCode(code, message);

  return (
    <EmptyState
      size="medium"
      variant="negative"
      icon={<WarningCircleIcon />}
      title={t("state.error.title")}
      description={
        <>
          {detail}
          <span className="block text-neutral-content-subtler mt-tighter">{t("state.error.description")}</span>
        </>
      }
      actions={
        onRetry ? (
          <Button look="outlined" onClick={onRetry}>
            {t("common.retry")}
          </Button>
        ) : undefined
      }
      data-testid="mzs-error-state"
    />
  );
};

/** 表单/行内错误文案：优先本地化错误码，其次字段级信息。 */
export const useErrorMessage = () => {
  const { t } = useI18n();
  return (error: unknown): string => {
    if (error instanceof MzsApiError) {
      const fieldMessages = error.fields ? Object.values(error.fields).flat().join("；") : "";
      const base = translateErrorCode(error.code, error.message);
      return fieldMessages ? `${base}：${fieldMessages}` : base;
    }
    if (error instanceof Error) return error.message;
    return t("error.PERSISTENCE_UNAVAILABLE");
  };
};
