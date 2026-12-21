import { useMemo } from "react";
import { Menu } from "../Menu/Menu";
import { useI18n } from "../../../i18n";

const lockedActionTooltip = (action) => `Unlock this tab before ${action}`;

export const TabsMenu = ({
  onClick,
  editable = true,
  closable = true,
  clonable = true,
  lockable = false,
  locked = false,
  virtual = false,
}) => {
  const { t } = useI18n();
  const items = useMemo(
    () => [
      {
        key: "edit",
        title: t("dm.tabs.rename"),
        visible: editable && !virtual,
        disabled: locked,
        tooltip: locked ? lockedActionTooltip("renaming") : undefined,
        action: () => onClick("edit"),
      },
      {
        key: "duplicate",
        title: t("dm.tabs.duplicate"),
        visible: !virtual && clonable,
        action: () => onClick("duplicate"),
        willLeave: true,
      },
      {
        key: "lock",
        title: locked ? "Unlock" : "Lock",
        visible: lockable && !virtual,
        action: () => onClick("lock"),
        willLeave: true,
      },
      {
        key: "save",
        title: t("dm.tabs.save"),
        visible: virtual,
        action: () => onClick("save"),
        willLeave: true,
      },
    ],
    [editable, clonable, lockable, locked, virtual, onClick, t],
  );

  const showDivider = useMemo(() => closable && items.some(({ visible }) => visible), [closable, items]);

  return (
    <Menu size="medium" onClick={(e) => e.domEvent.stopPropagation()}>
      {items.map((item) =>
        item.visible ? (
          <Menu.Item
            key={item.key}
            onClick={() => !item.disabled && item.action()}
            disabled={item.disabled}
            tooltip={item.tooltip}
            data-leave={item.willLeave}
          >
            {item.title}
          </Menu.Item>
        ) : null,
      )}

      {closable ? (
        <>
          {showDivider && <Menu.Divider />}
          <Menu.Item
            onClick={() => !locked && onClick("close")}
            disabled={locked}
            tooltip={locked ? lockedActionTooltip("closing") : undefined}
            data-leave
          >
            {t("dm.tabs.close")}
          </Menu.Item>
        </>
      ) : null}
    </Menu>
  );
};
