import { useI18n } from "../../../i18n";
import { useCopyText } from "@humansignal/core";
import { IconEllipsis, IconLink } from "@humansignal/icons";
import { Button, ToastType, useToast } from "@humansignal/ui";
import { observer } from "mobx-react";
import { type FC, useCallback, useMemo, useState } from "react";
import { cn } from "../../../utils/bem";
import { emitRegionMenuAction } from "../../../utils/labelingTelemetry";
import { ContextMenu, type ContextMenuAction, ContextMenuTrigger, type MenuActionOnClick } from "../../ContextMenu";

export const RegionContextMenu: FC<{ item: any }> = observer(({ item }: { item: any }) => {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const regionLink = useMemo(() => {
    const url = new URL(window.location.href);
    if (item.annotation.pk) {
      url.searchParams.set("annotation", item.annotation.pk);
    }
    if (item.id) {
      url.searchParams.set("region", item.id.split("#")[0]);
    }
    return url.toString();
  }, [item]);
  const [copyLink] = useCopyText({ defaultText: regionLink });
  const toast = useToast();

  const onCopyLink = useCallback<MenuActionOnClick>(
    (_, ctx) => {
      copyLink();
      emitRegionMenuAction(item.annotation?.store, item.annotation, "copy_link", {
        region_id: item.id,
        region_type: item.type ?? null,
      });
      ctx.dropdown?.close();
      toast.show({
        message: t("editor.sidepanels.region_link_copied"),
        type: ToastType.info,
      });
    },
    [copyLink, item.annotation, item.id, item.type, toast, t],
  );

  const actions = useMemo<ContextMenuAction[]>(
    () => [
      {
        label: t("editor.sidepanels.copy_region_link"),
        onClick: onCopyLink,
        icon: <IconLink />,
      },
    ],
    [onCopyLink, t],
  );

  return (
    <ContextMenuTrigger
      className={cn("region-context-menu").mod({ open }).toClassName()}
      content={<ContextMenu actions={actions} />}
      onToggle={(isOpen) => setOpen(isOpen)}
    >
      <Button variant="neutral" look="ghost" size="smaller" aria-label="Region options">
        <IconEllipsis />
      </Button>
    </ContextMenuTrigger>
  );
});
