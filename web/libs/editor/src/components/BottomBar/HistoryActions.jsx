import { observer } from "mobx-react";
import {
  ArrowCounterClockwiseIcon,
  ArrowUUpLeftIcon,
  ArrowUUpRightIcon,
  IconRedo,
  IconReset,
  IconUndo,
} from "@humansignal/icons";
import { Tooltip, Button } from "@humansignal/ui";
import { useI18n } from "../../i18n";
import { cn } from "../../utils/bem";
import "./HistoryActions.prefix.css";

export const EditingHistory = observer(({ entity }) => {
  const { t } = useI18n();
  const { history } = entity;

  return (
    <div className={cn("history-buttons").toClassName()}>
      <Tooltip title={t("editor.bottombar.undo")}>
        <Button
          variant="neutral"
          size="small"
          aria-label={t("editor.bottombar.undo")}
          look="ghost"
          disabled={!history?.canUndo}
          onClick={() => entity.undo()}
          className="aspect-square"
          leading={<ArrowUUpLeftIcon size={24} />}
          data-testid="bottombar-undo-button"
        />
      </Tooltip>
      <Tooltip title={t("editor.bottombar.redo")}>
        <Button
          variant="neutral"
          size="small"
          look="ghost"
          aria-label={t("editor.bottombar.redo")}
          disabled={!history?.canRedo}
          onClick={() => entity.redo()}
          className="aspect-square"
          leading={<ArrowUUpRightIcon size={24} />}
          data-testid="bottombar-redo-button"
        />
      </Tooltip>
      <Tooltip title={t("editor.bottombar.reset")}>
        <Button
          variant="negative"
          look="ghost"
          size="small"
          aria-label={t("editor.bottombar.reset")}
          disabled={!history?.canUndo}
          onClick={() => history?.reset()}
          className="aspect-square"
          leading={<ArrowCounterClockwiseIcon size={24} />}
          data-testid="bottombar-reset-button"
        />
      </Tooltip>
    </div>
  );
});
