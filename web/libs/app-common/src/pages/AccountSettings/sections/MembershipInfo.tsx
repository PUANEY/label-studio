import { format } from "date-fns";
import styles from "./MembershipInfo.module.css";
import { useQuery } from "@tanstack/react-query";
import { getApiInstance } from "@humansignal/core";
import { useMemo } from "react";
import type { WrappedResponse } from "@humansignal/core/lib/api-proxy/types";
import { useAuth } from "@humansignal/core/providers/AuthProvider";
import { accountSettingsStrings, accountT, useAccountSettingsI18n } from "../accountSettingsI18n";

function formatDate(date: string, locale: string) {
  return format(new Date(date), locale === "zh-CN" ? "yyyy年M月d日 HH:mm" : "dd MMM yyyy, hh:mm a");
}

export const MembershipInfo = () => {
  const { locale } = useAccountSettingsI18n();
  const { user } = useAuth();
  const dateJoined = useMemo(() => {
    if (!user?.date_joined) return null;
    return formatDate(user.date_joined, locale);
  }, [user?.date_joined, locale]);

  const membership = useQuery({
    queryKey: [user?.active_organization, user?.id, "user-membership"],
    async queryFn() {
      if (!user) return {};
      const api = getApiInstance();
      const response = (await api.invoke("userMemberships", {
        pk: user.active_organization,
        userPk: user.id,
      })) as WrappedResponse<{
        user: number;
        organization: number;
        contributed_projects_count: number;
        annotations_count: number;
        created_at: string;
        role?: string;
        user_type?: string;
      }>;

      const annotationCount = response?.annotations_count;
      const contributions = response?.contributed_projects_count;
      const role = response.user_type === "viewonly" ? "VO" : response.role || "OW";

      return {
        annotationCount,
        contributions,
        role,
      };
    },
  });

  const organization = useQuery({
    queryKey: ["organization", user?.active_organization],
    async queryFn() {
      if (!user) return null;
      if (!window?.APP_SETTINGS?.billing) return null;
      const api = getApiInstance();
      const organization = (await api.invoke("organization", {
        pk: user.active_organization,
      })) as WrappedResponse<{
        id: number;
        external_id: string;
        title: string;
        token: string;
        default_role: string;
        created_at: string;
      }>;

      if (!organization.$meta.ok) {
        return null;
      }

      return {
        ...organization,
        createdAt: organization.created_at,
      } as const;
    },
  });

  return (
    <div className={styles.membershipInfo} id="membership-info">
      <div className="flex gap-tight w-full justify-between">
        <div>{accountT("account.userId")}</div>
        <div>{user?.id}</div>
      </div>

      <div className="flex gap-tight w-full justify-between">
        <div>{accountT("account.registrationDate")}</div>
        <div>{dateJoined}</div>
      </div>

      <div className="flex gap-tight w-full justify-between">
        <div>{accountT("account.annotationsSubmitted")}</div>
        <div>{membership.data?.annotationCount}</div>
      </div>

      <div className="flex gap-tight w-full justify-between">
        <div>{accountT("account.projectsContributed")}</div>
        <div>{membership.data?.contributions}</div>
      </div>

      <div className={styles.divider} />

      {user?.active_organization_meta && (
        <div className="flex gap-tight w-full justify-between">
          <div>{accountT("account.organization")}</div>
          <div>{user.active_organization_meta.title}</div>
        </div>
      )}

      {membership.data?.role && (
        <div className="flex gap-tight w-full justify-between">
          <div>{accountT("account.myRole")}</div>
          <div>
            {`account.role.${membership.data.role}` in accountSettingsStrings
              ? accountT(`account.role.${membership.data.role}`)
              : membership.data.role}
          </div>
        </div>
      )}

      <div className="flex gap-tight w-full justify-between">
        <div>{accountT("account.organizationId")}</div>
        <div>{user?.active_organization}</div>
      </div>

      {user?.active_organization_meta && (
        <div className="flex gap-tight w-full justify-between">
          <div>{accountT("account.owner")}</div>
          <div>{user.active_organization_meta.email}</div>
        </div>
      )}

      {organization.data?.createdAt && (
        <div className="flex gap-tight w-full justify-between">
          <div>{accountT("account.created")}</div>
          <div>{formatDate(organization.data.createdAt, locale)}</div>
        </div>
      )}
    </div>
  );
};
