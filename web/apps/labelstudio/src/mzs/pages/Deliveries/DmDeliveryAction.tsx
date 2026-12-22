import { Alert } from "antd5";
import { useState } from "react";
import { useHistory, useLocation } from "react-router";
import { usePermissions } from "../../api/hooks";
import { useI18n } from "../../i18n";
import { DeliveryCreateModal } from "./DeliveryCreateModal";
import { type DeliveryLocationState, openDeliveryDetail } from "./deliveryFlow";

interface Props {
  projectId: number;
  projectTitle: string;
  selectedTaskIds: number[];
  onClose: () => void;
}

export function DmDeliveryAction({ projectId, projectTitle, selectedTaskIds, onClose }: Props) {
  const history = useHistory<DeliveryLocationState>();
  const location = useLocation<DeliveryLocationState>();
  const { t } = useI18n();
  const { has, isError } = usePermissions();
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
        // Capture the live DM URL, including native history updates that React Router hasn't seen.
        const taskList = { pathname: location.pathname, search: window.location.search, hash: window.location.hash };
        onClose();
        openDeliveryDetail(history, delivery.id, location, taskList);
      }}
    />
  );
}
