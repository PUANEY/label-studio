import { useSDK } from "../../providers/SDKProvider";
import { Button } from "@humansignal/ui";
import { useI18n } from "../../i18n";

const SDKButton = ({ eventName, testId, labelKey, ...props }) => {
  const sdk = useSDK();
  const { t } = useI18n();

  return sdk.hasHandler(eventName) ? (
    <Button
      {...props}
      size={props.size ?? "small"}
      look={props.look ?? "outlined"}
      variant={props.variant ?? "neutral"}
      aria-label={labelKey ? t(labelKey) : `${eventName.replace("Clicked", "")} button`}
      data-testid={testId}
      onClick={() => {
        sdk.invoke(eventName);
      }}
    />
  ) : null;
};

export const SettingsButton = ({ ...props }) => {
  return <SDKButton {...props} eventName="settingsClicked" />;
};

export const ImportButton = ({ ...props }) => {
  return (
    <SDKButton {...props} eventName="importClicked" testId="dm-import-button" labelKey="dm.toolbar.import_button" />
  );
};

export const ExportButton = ({ ...props }) => {
  return (
    <SDKButton {...props} eventName="exportClicked" testId="dm-export-button" labelKey="dm.toolbar.export_button" />
  );
};
