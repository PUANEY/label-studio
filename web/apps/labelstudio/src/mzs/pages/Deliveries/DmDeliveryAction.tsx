import { Alert } from "antd5";
import { useState } from "react";
import { useHistory, useLocation } from "react-router";
import { usePermissions } from "../../api/hooks";
import { useI18n } from "../../i18n";
import { DeliveryCreateModal } from "./DeliveryCreateModal";
import { DELIVERY_PATH, type DeliveryLocationState, deliverySearch, isTaskListLocation } from "./deliveryFlow";

interface Props {
  projectId: number;
  projectTitle: string;
  selectedTaskIds: number[];
  onClose: () => void;
}

export function DmDeliveryAction({ projectId, projectTitle, selectedTaskIds, onClose }: Props) {
  const history = useHistory<DeliveryLocationState>();
  const { pathname } = useLocation();
  const { t } = useI18n();
  const { has, isError } = usePermissions();
  const [taskList] = useState(() => ({ pathname, search: window.location.search, hash: window.location.hash }));
  const [accepted, setAccepted] = useState<string>();
  if (accepted) return <Alert type="success" showIcon closable message={accepted} onClose={onClose} />;
  if (isError || !has("projects.view") || !has("deliveries.create")) return null;

  return (
    <DeliveryCreateModal
      selection={{ projectId, projectTitle, taskIds: selectedTaskIds }}
      onClose={onClose}
      onCreated={({ delivery }) => {
        if (!has("deliveries.view")) {
          setAccepted(t("deliveries.created", { number: delivery.number }));
          return;
        }
        onClose();
        // Native DM updates window.history directly when filters or views change.
        // Synchronize that entry with React Router before pushing the detail route.
        if (isTaskListLocation(taskList)) history.replace(taskList);
        history.push({
          pathname: DELIVERY_PATH,
          search: deliverySearch("", delivery.id),
          state: { taskList: isTaskListLocation(taskList) ? taskList : undefined },
        });
      }}
    />
  );
}
