import { inject, observer } from "mobx-react";
import { useI18n } from "../../../i18n";
import { z } from "zod";
import { Button, Dropdown, Tooltip } from "@humansignal/ui";
import { SlidersHorizontalIcon } from "@humansignal/icons";
import { Form, FormNumberInput, FormToggle, useAppForm } from "@humansignal/app-common/forms";

type GridView = {
  type: string;
  gridWidth: number;
  gridFitImagesToWidth: boolean;
  fieldsAsColumns?: { type: string }[];
  isLockedByManager?: boolean;
  lockedUpdateMessage?: string;
  setGridWidth: (width: number) => void;
  setFitImagesToWidth: (fit: boolean) => void;
};

const schema = z.object({
  gridWidth: z.number().int().min(1).max(10),
  fitImagesToWidth: z.boolean(),
});

// The grid follows the change at once: the view saves itself, so the form only needs to hand the value over.
const APPLY_DELAY = 150;

const injector = inject(({ store }: { store: { currentView: GridView } }) => ({ view: store?.currentView }));

const GridSettings = observer(({ view, hasImage }: { view: GridView; hasImage: boolean }) => {
  const { t } = useI18n();
  const form = useAppForm({
    schema,
    values: { gridWidth: view.gridWidth, fitImagesToWidth: Boolean(view.gridFitImagesToWidth) },
    autosave: APPLY_DELAY,
    onSubmit: async ({ gridWidth, fitImagesToWidth }) => {
      if (gridWidth !== view.gridWidth) view.setGridWidth(gridWidth);
      if (fitImagesToWidth !== Boolean(view.gridFitImagesToWidth)) view.setFitImagesToWidth(fitImagesToWidth);
    },
  });

  return (
    <Form form={form} gap="base" className="w-max p-base">
      <FormNumberInput
        form={form}
        name="gridWidth"
        label={t("dm.toolbar.columns")}
        layout="inline"
        size="small"
        min={1}
        max={10}
      />
      {hasImage && (
        <FormToggle form={form} name="fitImagesToWidth" label={t("dm.toolbar.fit_images_to_width")} align="end" />
      )}
    </Form>
  );
});

export const GridWidthButton = injector(
  observer(({ view, size }: { view?: GridView; size?: "small" | "medium" }) => {
    const { t } = useI18n();
    if (!view || view.type !== "grid") return null;

    const isLocked = Boolean(view.isLockedByManager);
    const hasImage = (view.fieldsAsColumns ?? []).some(({ type }) => type === "Image");

    const button = (
      <Dropdown.Trigger disabled={isLocked} content={<GridSettings view={view} hasImage={hasImage} />}>
        <Button
          size={size}
          variant="neutral"
          look="outlined"
          disabled={isLocked}
          aria-label={t("dm.toolbar.grid_settings")}
          leading={<SlidersHorizontalIcon aria-hidden="true" />}
          data-testid="dm-grid-width-button"
        />
      </Dropdown.Trigger>
    );

    return isLocked ? <Tooltip title={view.lockedUpdateMessage}>{button}</Tooltip> : button;
  }),
);
