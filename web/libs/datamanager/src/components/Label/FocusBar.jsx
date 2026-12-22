import { Button, ModalWindow } from "@humansignal/ui";
import { ArrowLeftIcon, CaretLeftIcon, CaretRightIcon } from "@phosphor-icons/react";
import { observer } from "mobx-react-lite";
import { useI18n } from "../../i18n";

export const FocusBar = observer(({ store }) => {
  const { t, isZh } = useI18n();
  const { focus } = store.SDK;
  const current = store.taskStore.selected?.id;
  return (
    <div
      className="flex flex-wrap items-center gap-tight border-b border-neutral-border bg-neutral-background px-wide py-3"
      data-testid="mzs-focus"
    >
      <Button size="small" look="ghost" variant="neutral" leading={<ArrowLeftIcon />} onClick={() => focus.leave()}>
        {t("dm.focus.back")}
      </Button>
      <span
        className="flex-1 border-l border-neutral-border pl-base text-sm font-medium tabular-nums"
        aria-live="polite"
      >
        {current && t("dm.focus.task", { id: current })}
      </span>
      {[-1, 1].map((delta) => (
        <Button
          key={delta}
          size="small"
          look="outlined"
          variant="neutral"
          disabled={!focus.neighbor(delta)}
          onClick={() => focus.move(delta)}
          leading={delta < 0 ? <CaretLeftIcon /> : <CaretRightIcon />}
        >
          {t(delta < 0 ? "dm.focus.previous" : "dm.focus.next")}
        </Button>
      ))}
      <ModalWindow
        open={!!focus.prompt}
        onOpenChange={(open) => {
          if (!open) focus.choose("keep");
        }}
        title={t("dm.focus.unsaved")}
        description={t("dm.focus.saveHint")}
        size="small"
        placement="center"
        dataTestId="mzs-focus-prompt"
        footer={
          <div className="flex flex-wrap justify-end gap-tight">
            <Button variant="neutral" look="outlined" onClick={() => focus.choose("keep")}>
              {isZh ? "继续编辑" : "Keep editing"}
            </Button>
            <Button variant="negative" look="outlined" onClick={() => focus.choose("discard")}>
              {isZh ? "放弃修改" : "Discard changes"}
            </Button>
            <Button onClick={() => focus.choose("save")}>{isZh ? "保存并继续" : "Save and continue"}</Button>
          </div>
        }
      >
        <span className="sr-only">{t("dm.focus.unsaved")}</span>
      </ModalWindow>
    </div>
  );
});
