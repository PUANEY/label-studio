import { observer } from "mobx-react";
import { IconRedo, IconRemove, IconUndo } from "@humansignal/icons";
import { Button } from "@humansignal/ui";
import { useI18n } from "../../i18n";
import { cn } from "../../utils/bem";
import "./HistoryActions.prefix.css";

export const EditingHistory = observer(({ entity }) => {
  const { t } = useI18n();
  const { history } = entity;

  return (
    <div className={cn("history-buttons").toClassName()}>
      <Button
        variant="neutral"
        look="ghost"
        aria-label={t("editor.bottombar.undo")}
        className="!p-0"
        tooltip={t("editor.bottombar.undo")}
        disabled={!history?.canUndo}
        onClick={() => entity.undo()}
      >
        <IconUndo />
      </Button>
      <Button
        variant="neutral"
        look="ghost"
        aria-label={t("editor.bottombar.redo")}
        className="!p-0"
        tooltip={t("editor.bottombar.redo")}
        disabled={!history?.canRedo}
        onClick={() => entity.redo()}
        leading={<IconRedo />}
      />
      <Button
        look="ghost"
        variant="negative"
        aria-label={t("editor.bottombar.reset")}
        tooltip={t("editor.bottombar.reset")}
        className="!p-0"
        disabled={!history?.canUndo}
        onClick={() => history?.reset()}
        leading={<IconRemove />}
      />
    </div>
  );
});
