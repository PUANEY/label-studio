import { useCallback, useContext, useState } from "react";

import { format, formatDistanceToNow, parseISO } from "date-fns";
import { Menu } from "../../../components";
import { Button, ConfirmDialog, Dropdown } from "@humansignal/ui";
import { IconInfoOutline, AnnotationPredictionIcon, IconEllipsis } from "@humansignal/icons";
import { Tooltip } from "@humansignal/ui";
import { ApiContext } from "../../../providers/ApiProvider";
import { cn } from "../../../utils/bem";
import { useSettingsCopy } from "../settingsCopy";
import { zhCN } from "date-fns/locale";

import "./PredictionsList.prefix.css";

export const PredictionsList = ({ project, versions, fetchVersions }) => {
  const api = useContext(ApiContext);

  const onDelete = useCallback(
    async (version) => {
      await api.callApi("deletePredictions", {
        params: {
          pk: project.id,
        },
        body: {
          model_version: version.model_version,
        },
      });
      await fetchVersions();
    },
    [fetchVersions, api],
  );

  return (
    <div style={{ maxWidth: 680 }}>
      {versions.map((v) => (
        <VersionCard key={v.model_version} version={v} onDelete={onDelete} />
      ))}
    </div>
  );
};

const VersionCard = ({ version, selected, onSelect, editable, onDelete }) => {
  const copy = useSettingsCopy();
  const rootClass = cn("prediction-card");

  // The version to delete once confirmed; the card's menu closes as soon as Delete is used.
  const [pendingDelete, setPendingDelete] = useState(null);
  const confirmDelete = setPendingDelete;

  return (
    <div className={rootClass.toClassName()}>
      <div>
        <div className={rootClass.elem("title").toClassName()}>
          {version.model_version}
          {version.model_version === "undefined" && (
            <Tooltip
              title={copy(
                "Model version is undefined. Likely means that model_version field was missing when predictions were imported.",
                "模型版本未定义。导入预测结果时可能缺少 model_version 字段。",
              )}
            >
              <IconInfoOutline className={cn("help-icon").toClassName()} width="14" height="14" />
            </Tooltip>
          )}
        </div>
        <div className={rootClass.elem("meta").toClassName()}>
          <div className={rootClass.elem("group").toClassName()}>
            <AnnotationPredictionIcon className="text-accent-fig-base" />
            &nbsp;{version.count}
          </div>
          <div className={rootClass.elem("group").toClassName()}>
            {copy("Last prediction created", "最近一次预测创建于")}&nbsp;
            <Tooltip title={format(parseISO(version.latest), "yyyy-MM-dd HH:mm:ss")}>
              <span>
                {formatDistanceToNow(parseISO(version.latest), {
                  addSuffix: true,
                  locale: copy(undefined, zhCN),
                })}
              </span>
            </Tooltip>
          </div>
        </div>
      </div>
      <div className={rootClass.elem("menu").toClassName()}>
        <Dropdown.Trigger
          align="right"
          content={
            <Menu size="medium" contextual>
              <Menu.Item onClick={() => confirmDelete(version)} isDangerous>
                {copy("Delete", "删除")}{" "}
              </Menu.Item>
            </Menu>
          }
        >
          <Button look="ghost">
            <IconEllipsis />
          </Button>
        </Dropdown.Trigger>
      </div>
      <ConfirmDialog
        open={pendingDelete !== null}
        onOpenChange={(open) => !open && setPendingDelete(null)}
        title={copy("Delete Predictions", "删除预测结果")}
        buttonLook="destructive"
        onOk={() => onDelete?.(pendingDelete)}
      >
        {copy("This action cannot be undone. Are you sure?", "此操作无法撤销。确定继续吗？")}
      </ConfirmDialog>
    </div>
  );
};
