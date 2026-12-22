import { formatDistanceToNow, format, parseISO } from "date-fns";
import { useCallback, useContext, useState } from "react";

import truncate from "truncate-middle";
import { Menu } from "../../../components";
import { Button, ConfirmDialog, Dropdown } from "@humansignal/ui";
import { Oneof } from "../../../components/Oneof/Oneof";
import { IconEllipsis } from "@humansignal/icons";
import { Tooltip } from "@humansignal/ui";
import { ApiContext } from "../../../providers/ApiProvider";
import { cn } from "../../../utils/bem";
import { useSettingsCopy } from "../settingsCopy";
import { zhCN } from "date-fns/locale";

import "./MachineLearningList.prefix.css";

export const MachineLearningList = ({ backends, fetchBackends, onEdit, onTestRequest, onStartTraining }) => {
  const api = useContext(ApiContext);

  const onDeleteModel = useCallback(
    async (backend) => {
      await api.callApi("deleteMLBackend", {
        params: {
          pk: backend.id,
        },
      });
      await fetchBackends();
    },
    [fetchBackends, api],
  );

  return (
    <div>
      {backends.map((backend) => (
        <BackendCard
          key={backend.id}
          backend={backend}
          onStartTrain={onStartTraining}
          onDelete={onDeleteModel}
          onEdit={onEdit}
          onTestRequest={onTestRequest}
        />
      ))}
    </div>
  );
};

const BackendCard = ({ backend, onStartTrain, onEdit, onDelete, onTestRequest }) => {
  const copy = useSettingsCopy();
  // The backend to delete once confirmed; the card's menu closes as soon as Delete is used.
  const [pendingDelete, setPendingDelete] = useState(null);
  const confirmDelete = setPendingDelete;

  const rootClass = cn("backend-card");

  return (
    <div className={rootClass.toClassName()}>
      <div className={rootClass.elem("title-container").toClassName()}>
        <div>
          <BackendState backend={backend} />
          <div className={rootClass.elem("title").toClassName()}>{backend.title}</div>
        </div>

        <div className={rootClass.elem("menu").toClassName()}>
          <Dropdown.Trigger
            align="right"
            content={
              <Menu size="medium" contextual>
                <Menu.Item onClick={() => onEdit(backend)}>{copy("Edit", "编辑")}</Menu.Item>
                <Menu.Item onClick={() => onTestRequest(backend)}>
                  {copy("Send Test Request", "发送测试请求")}
                </Menu.Item>
                <Menu.Item onClick={() => onStartTrain(backend)}>{copy("Start Training", "开始训练")}</Menu.Item>
                <Menu.Divider />
                <Menu.Item onClick={() => confirmDelete(backend)} isDangerous>
                  {copy("Delete", "删除")}{" "}
                </Menu.Item>
              </Menu>
            }
          >
            <Button
              look="ghost"
              size="small"
              className="!p-0"
              aria-label={copy("Machine learning model options", "机器学习模型选项")}
            >
              <IconEllipsis />
            </Button>
          </Dropdown.Trigger>
        </div>
      </div>

      <div className={rootClass.elem("meta").toClassName()}>
        <div className={rootClass.elem("group").toClassName()}>{truncate(backend.url, 20, 10, "...")}</div>
        <div className={rootClass.elem("group").toClassName()}>
          <Tooltip title={format(parseISO(backend.created_at), "yyyy-MM-dd HH:mm:ss")}>
            <span>
              {copy("Created", "创建于")}&nbsp;
              {formatDistanceToNow(parseISO(backend.created_at), {
                addSuffix: true,
                locale: copy(undefined, zhCN),
              })}
            </span>
          </Tooltip>
        </div>
      </div>
      <ConfirmDialog
        open={pendingDelete !== null}
        onOpenChange={(open) => !open && setPendingDelete(null)}
        title={copy("Delete ML Backend", "删除机器学习后端")}
        buttonLook="destructive"
        onOk={() => onDelete?.(pendingDelete)}
      >
        {copy("This action cannot be undone. Are you sure?", "此操作无法撤销。确定继续吗？")}
      </ConfirmDialog>
    </div>
  );
};

const BackendState = ({ backend }) => {
  const copy = useSettingsCopy();
  const { state } = backend;

  return (
    <div className={cn("ml").elem("status").toClassName()}>
      <span className={cn("ml").elem("indicator").mod({ state }).toClassName()} />
      <Oneof value={state} className={cn("ml").elem("status-label").toClassName()}>
        <span case="DI">{copy("Disconnected", "未连接")}</span>
        <span case="CO">{copy("Connected", "已连接")}</span>
        <span case="ER">{copy("Error", "错误")}</span>
        <span case="TR">{copy("Training", "训练中")}</span>
        <span case="PR">{copy("Predicting", "预测中")}</span>
      </Oneof>
    </div>
  );
};
