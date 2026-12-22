import { inject, observer } from "mobx-react";
import { useI18n } from "../../../i18n";
import { SquaresFourIcon, ListIcon } from "@humansignal/icons";
import { SegmentedControl, Tooltip } from "@humansignal/ui";

const viewInjector = inject(({ store }) => ({
  view: store.currentView,
}));

export const ViewToggle = viewInjector(
  observer(({ view, size }) => {
    const { t } = useI18n();
    const isLocked = view?.isLockedByManager;

    const control = (
      <SegmentedControl
        size={size}
        aria-label={t("dm.toolbar.view")}
        data-testid="dm-view-toggle"
        selectedOption={view.type}
        onChange={(type) => view.setType(type)}
        disabled={isLocked}
        options={[
          {
            value: "list",
            label: <ListIcon weight="bold" />,
            tooltip: isLocked ? undefined : "List view",
            "aria-label": t("dm.toolbar.list_view"),
          },
          {
            value: "grid",
            label: <SquaresFourIcon weight="bold" />,
            tooltip: isLocked ? undefined : "Grid view",
            "aria-label": t("dm.toolbar.grid_view"),
          },
        ]}
      />
    );

    // Disabled buttons ignore hover, so the lock reason sits on a wrapper.
    return isLocked ? (
      <Tooltip title={view?.lockedUpdateMessage}>
        <div>{control}</div>
      </Tooltip>
    ) : (
      control
    );
  }),
);
