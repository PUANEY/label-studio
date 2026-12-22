/**
 * 行内操作列：显式进入标注 / 单条删除（源数据沿用既有的 show-source 列）。
 *
 * - 只在宿主通过 `interfaces.mzsRowActions` 打开时渲染；`mzsRowLabel` / `mzsRowDelete` 控制单个动作。
 * - 进入标注走 DM 既有的 `startLabeling({ id })`；删除走原生 `DELETE /api/tasks/{id}`（契约保留的单条删除）。
 * - 删除前在单元格内二次确认，失败用 DM 的 toast 提示，不阻塞列表。
 */

import { useState, type ComponentType, type ReactNode } from "react";
import { Button, Tooltip } from "@humansignal/ui";
import { useI18n } from "../../../i18n";

type ActionButtonProps = {
  action: "label" | "delete" | "confirm" | "cancel";
  busy?: boolean;
  disabled?: boolean;
  onClick: () => void;
  "data-testid": string;
  children: ReactNode;
};

const DefaultActionButton = ({ action, busy, ...props }: ActionButtonProps) => (
  <Button
    {...props}
    size="smaller"
    look={action === "confirm" ? "filled" : action === "cancel" ? "outlined" : "ghost"}
    variant={action === "label" ? "primary" : action === "cancel" ? "neutral" : "negative"}
    waiting={busy}
  />
);

interface RowActionsProps {
  taskId: number | string;
  view: {
    root?: {
      startLabeling?: (item: { id: number | string }, options?: { pushState?: boolean }) => void;
      SDK?: {
        hasInterface?: (name: string) => boolean;
        invoke?: (name: string, params?: unknown) => void;
        appUI?: {
          RowActionButton?: ComponentType<ActionButtonProps>;
          RowActionTooltip?: ComponentType<{ title: string; children: ReactNode }>;
        };
      };
    };
    reload?: (options?: { interaction?: string }) => unknown;
  };
  api: { deleteTask?: (params: { taskID: number | string }) => Promise<unknown> };
}

export const RowActions = ({ taskId, view, api }: RowActionsProps) => {
  const { t } = useI18n();
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);

  const root = view.root;
  const ActionButton = root?.SDK?.appUI?.RowActionButton ?? DefaultActionButton;
  const ActionTooltip = root?.SDK?.appUI?.RowActionTooltip ?? Tooltip;
  const canLabel = root?.SDK?.hasInterface?.("mzsRowLabel") !== false;
  const canDelete = root?.SDK?.hasInterface?.("mzsRowDelete") === true;

  const onLabel = () => {
    root?.startLabeling?.({ id: taskId });
  };

  const onDelete = async () => {
    if (!api.deleteTask || busy) return;
    setBusy(true);
    try {
      const result = (await api.deleteTask({ taskID: taskId })) as { error?: string; status?: number } | null;
      if (result?.error || (result?.status && result.status >= 400)) {
        throw new Error(result.error ?? String(result.status));
      }
      setConfirming(false);
      await view.reload?.({ interaction: "filter" });
    } catch (error) {
      root?.SDK?.invoke?.("toast", {
        message: `${t("dm.row_actions.delete_failed")}: ${String((error as Error)?.message ?? error)}`,
        type: "error",
      });
    } finally {
      setBusy(false);
    }
  };

  if (confirming) {
    return (
      <div className="flex items-center gap-tightest" data-testid={`mzs-row-confirm-${taskId}`}>
        <ActionTooltip title={t("dm.row_actions.delete_hint")}>
          <span>
            <ActionButton
              action="confirm"
              busy={busy}
              onClick={onDelete}
              data-testid={`mzs-row-delete-confirm-${taskId}`}
            >
              {t("dm.row_actions.delete_confirm")}
            </ActionButton>
          </span>
        </ActionTooltip>
        <ActionButton
          action="cancel"
          disabled={busy}
          onClick={() => setConfirming(false)}
          data-testid={`mzs-row-delete-cancel-${taskId}`}
        >
          {t("dm.row_actions.delete_cancel")}
        </ActionButton>
      </div>
    );
  }

  return (
    <div className="flex items-center gap-tightest" data-testid={`mzs-row-actions-${taskId}`}>
      {canLabel && (
        <ActionButton action="label" onClick={onLabel} data-testid={`mzs-row-label-${taskId}`}>
          {t("dm.row_actions.label")}
        </ActionButton>
      )}
      {canDelete && (
        <ActionButton action="delete" onClick={() => setConfirming(true)} data-testid={`mzs-row-delete-${taskId}`}>
          {t("dm.row_actions.delete")}
        </ActionButton>
      )}
    </div>
  );
};
