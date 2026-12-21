import { useI18n } from "../../../i18n";
import { observer } from "mobx-react";
import { type FC, useCallback, useEffect, useMemo, useState } from "react";
import { cn } from "../../../utils/bem";
import { PanelBase, type PanelProps } from "../PanelBase";
import { OutlinerTree } from "./OutlinerTree";
import { ViewControls } from "./ViewControls";
import "./OutlinerPanel.prefix.css";
import { IconInfo, IconLsLabeling } from "@humansignal/icons";
import { EmptyState } from "../Components/EmptyState";
import { getDocsUrl } from "../../../utils/docs";
import { emitRegionListGrouped, emitRegionListSorted } from "../../../utils/labelingTelemetry";

// Local type definitions based on ViewControls and RegionStore
type GroupingOptions = "manual" | "label" | "type";
type OrderingOptions = "score" | "date" | "mediaStartTime";

interface OutlinerPanelProps extends PanelProps {
  regions: any;
}

interface OutlinerTreeComponentProps {
  regions: any;
}

const OutlinerFFClasses: string[] = [];

OutlinerFFClasses.push("ff_hide_all_regions");

const OutlinerPanelComponent: FC<OutlinerPanelProps> = ({ regions, ...props }) => {
  const { t } = useI18n();
  const [group, setGroup] = useState<GroupingOptions>(regions.group);
  const onOrderingChange = useCallback(
    (value: OrderingOptions) => {
      regions.setSort(value);
      const annotation = regions?.annotation;
      emitRegionListSorted(annotation?.store, annotation, {
        sort_key: regions.sort,
        ascending: regions.sortOrder === "asc",
      });
    },
    [regions],
  );

  const onGroupingChange = useCallback(
    (value: GroupingOptions) => {
      regions.setGrouping(value);
      setGroup(value);
      const annotation = regions?.annotation;
      emitRegionListGrouped(annotation?.store, annotation, { group_by: value });
    },
    [regions],
  );

  useEffect(() => {
    setGroup(regions.group);
  }, []);

  regions.setGrouping(group);

  return (
    <PanelBase {...props} name="outliner" mix={OutlinerFFClasses} title={t("editor.sidepanels.outliner")}>
      <ViewControls
        ordering={regions.sort}
        regions={regions}
        orderingDirection={regions.sortOrder}
        onOrderingChange={onOrderingChange}
        onGroupingChange={onGroupingChange}
      />
      <OutlinerTreeComponent regions={regions} />
    </PanelBase>
  );
};

const OutlinerStandAlone: FC<OutlinerPanelProps> = ({ regions }) => {
  const onOrderingChange = useCallback(
    (value: OrderingOptions) => {
      regions.setSort(value);
      const annotation = regions?.annotation;
      emitRegionListSorted(annotation?.store, annotation, {
        sort_key: regions.sort,
        ascending: regions.sortOrder === "asc",
      });
    },
    [regions],
  );

  const onGroupingChange = useCallback(
    (value: GroupingOptions) => {
      regions.setGrouping(value);
      const annotation = regions?.annotation;
      emitRegionListGrouped(annotation?.store, annotation, { group_by: value });
    },
    [regions],
  );

  return (
    <div
      className={cn("outliner")
        .mix(...OutlinerFFClasses)
        .toClassName()}
    >
      <ViewControls
        ordering={regions.sort}
        regions={regions}
        orderingDirection={regions.sortOrder}
        onOrderingChange={onOrderingChange}
        onGroupingChange={onGroupingChange}
      />
      <OutlinerTreeComponent regions={regions} />
    </div>
  );
};

const OutlinerEmptyState = () => {
  const { t } = useI18n();
  return (
    <EmptyState
      icon={<IconLsLabeling width={24} height={24} />}
      header={t("editor.sidepanels.outliner_empty")}
      description={t("editor.sidepanels.outliner_empty_hint")}
      learnMore={{
        href: getDocsUrl("guide/labeling"),
        text: t("editor.sidepanels.learn_more"),
        testId: "regions-panel-learn-more",
      }}
    />
  );
};

const OutlinerTreeComponent: FC<OutlinerTreeComponentProps> = observer(({ regions }) => {
  const { t } = useI18n();
  const allRegionsHidden = regions?.regions?.length > 0 && regions?.filter?.length === 0;
  const hasClassifications = regions?.classificationAreas?.length > 0;
  const hasContent = regions?.regions?.length > 0 || hasClassifications;

  const hiddenRegions = useMemo(() => {
    if (!regions?.regions?.length || !regions.filter?.length) return 0;

    return regions?.regions?.length - regions?.filter?.length;
  }, [regions?.regions?.length, regions?.filter?.length]);

  return (
    <>
      {allRegionsHidden && !hasClassifications ? (
        <div className={cn("filters-info").toClassName()}>
          <IconInfo width={21} height={20} />
          <div className={cn("filters-info").elem("filters-title").toClassName()}>
            {t("editor.sidepanels.outliner_all_hidden")}
          </div>
          <div className={cn("filters-info").elem("filters-description").toClassName()}>
            {t("editor.sidepanels.outliner_adjust_filters")}
          </div>
        </div>
      ) : hasContent ? (
        <>
          <OutlinerTree
            regions={regions}
            footer={
              hiddenRegions > 0 && (
                <div className={cn("filters-info").toClassName()}>
                  <IconInfo width={21} height={20} />
                  <div className={cn("filters-info").elem("filters-title").toClassName()}>
                    {hiddenRegions === 1
                      ? t("editor.sidepanels.hidden_region")
                      : t("editor.sidepanels.hidden_regions", { count: hiddenRegions })}
                  </div>
                  <div className={cn("filters-info").elem("filters-description").toClassName()}>
                    {t("editor.sidepanels.outliner_adjust_filters")}
                  </div>
                </div>
              )
            }
          />
        </>
      ) : (
        <OutlinerEmptyState />
      )}
    </>
  );
});

export const OutlinerComponent = observer(OutlinerStandAlone);

export const OutlinerPanel = observer(OutlinerPanelComponent);
