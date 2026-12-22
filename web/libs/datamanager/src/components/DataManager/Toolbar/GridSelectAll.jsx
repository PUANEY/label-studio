import { Checkbox } from "@humansignal/ui";
import { inject, observer } from "mobx-react";
import { useI18n } from "../../../i18n";

const viewInjector = inject(({ store }) => ({
  view: store.currentView,
}));

export const GridSelectAll = viewInjector(
  observer(({ view }) => {
    const { t } = useI18n();
    if (view?.type !== "grid") {
      return null;
    }

    const { selected } = view;
    const isAllSelected = selected.isAllSelected;
    const ariaLabel = t(isAllSelected ? "dm.selection.unselect_all_rows" : "dm.selection.select_all_rows");

    return (
      <label className="flex items-center justify-center h-wider w-wider border rounded-smaller">
        <Checkbox
          checked={isAllSelected}
          indeterminate={selected.isIndeterminate}
          onChange={() => view.selectAll()}
          ariaLabel={ariaLabel}
          data-testid="dm-grid-select-all"
        />
      </label>
    );
  }),
);
