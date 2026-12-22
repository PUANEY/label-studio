import { useCallback, useRef, useState } from "react";
import { Checkbox, Spinner } from "@humansignal/ui";
import { useAuth } from "@humansignal/core/providers/AuthProvider";
import { useAPI } from "@humansignal/core";
import { useAccountSettingsI18n } from "../accountSettingsI18n";

type NotificationCheckboxProps = {
  id: string;
  label: string;
  checked: boolean;
  onToggle: (e: React.ChangeEvent<HTMLInputElement>, id: string, setLoading: (isLoading: boolean) => void) => void;
};

const NotificationCheckbox = ({ id, label, checked, onToggle }: NotificationCheckboxProps) => {
  const [isLoading, setIsLoading] = useState(false);

  return (
    <div className="flex items-center gap-tight">
      <Checkbox checked={checked} disabled={isLoading} onChange={(e) => onToggle(e, id, setIsLoading)}>
        {label}
      </Checkbox>
      {isLoading && <Spinner size="small" />}
    </div>
  );
};

export const EmailPreferences = () => {
  const { t } = useAccountSettingsI18n();

  return (
    <div id="email-preferences" className="flex flex-col gap-base">
      {window.APP_SETTINGS?.billing?.enterprise ? (
        <EnterpriseEmailPreferences />
      ) : (
        <p>{t("account.emailPreferencesUnavailable")}</p>
      )}
    </div>
  );
};

const EnterpriseEmailPreferences = () => {
  const { user, refetch } = useAuth();
  const api = useAPI();
  const [emailNotificationSettings, setEmailNotificationSettings] = useState(
    user?.lse_fields?.email_notification_settings ?? {},
  );
  const emailNotificationSettingsRef = useRef(emailNotificationSettings);

  const toggleHandler = useCallback(
    async (setIsLoading: (isLoading: boolean) => void, callApiBody: any) => {
      setIsLoading(true);
      const response = await api.callApi("updateUser", {
        params: {
          pk: user?.id,
        },
        body: callApiBody,
      });
      // @ts-ignore
      if (response?.lse_fields?.email_notification_settings) {
        // @ts-ignore
        setEmailNotificationSettings(response.lse_fields.email_notification_settings);
        // @ts-ignore
        emailNotificationSettingsRef.current = response.lse_fields.email_notification_settings;
        refetch();
      }
      setIsLoading(false);
    },
    [user],
  );

  return (
    <>
      {Object.entries(emailNotificationSettings).map(([id, { value, label }]: [string, any]) => {
        const notificationToggleHandler = (
          e: React.ChangeEvent<HTMLInputElement>,
          id: string,
          setIsLoading: (isLoading: boolean) => void,
        ) => {
          const newEmailNotificationSettings: Record<string, any> = {};
          Object.entries(emailNotificationSettingsRef.current).forEach(([key, { value }]: [string, any]) => {
            if (key === id) {
              newEmailNotificationSettings[key] = e.target.checked;
            } else {
              newEmailNotificationSettings[key] = value;
            }
          });
          toggleHandler(setIsLoading, {
            email_notification_settings: newEmailNotificationSettings,
          });
        };
        return (
          <NotificationCheckbox key={id} id={id} label={label} checked={value} onToggle={notificationToggleHandler} />
        );
      })}
    </>
  );
};
