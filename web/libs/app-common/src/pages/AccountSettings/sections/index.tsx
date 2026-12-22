import "../../../i18n";
import { Profile } from "./Profile";
import { EmailPreferences } from "./EmailPreferences";
import { PersonalAccessToken, PersonalAccessTokenDescription } from "./PersonalAccessToken";
import { MembershipInfo } from "./MembershipInfo";
import { HotkeysManager } from "./Hotkeys";
import type React from "react";
import { PersonalJWTToken } from "./PersonalJWTToken";
import type { AuthTokenSettings } from "../types";
import { ABILITY, type AuthPermissions } from "@humansignal/core/providers/AuthProvider";
import { ff, isViewOnlyUser } from "@humansignal/core";
import type { APIUser } from "@humansignal/core/types/user";
import { Badge } from "@humansignal/ui";
import { accountT } from "../accountSettingsI18n";

export type SectionType = {
  title: string | React.ReactNode;
  id: string;
  component: React.FC;
  description?: React.FC;
  rendersOwnCards?: boolean;
};

export const accountSettingsSections = (
  settings: AuthTokenSettings,
  permissions: AuthPermissions,
  extraSections: SectionType[] = [],
  user?: APIUser | null,
): SectionType[] => {
  const canCreateTokens = permissions.can(ABILITY.can_create_tokens);
  const isViewOnly = isViewOnlyUser(user);

  return [
    {
      title: accountT("account.profile"),
      id: "personal-info",
      component: Profile,
      rendersOwnCards: true,
    },
    // Enterprise-injected sections (e.g. workforce "Skills & Expertise") render right after Profile.
    ...extraSections,
    !isViewOnly && {
      title: (
        <div className="flex items-center gap-tight">
          <span>{accountT("account.hotkeys")}</span>
          <Badge variant="beta" look="solid" shape="rounded">
            {accountT("account.hotkeysBeta")}
          </Badge>
        </div>
      ),
      id: "hotkeys",
      component: HotkeysManager,
      rendersOwnCards: true,
    },
    window.APP_SETTINGS?.billing?.enterprise && {
      title: accountT("account.emailPreferences"),
      id: "email-preferences",
      component: EmailPreferences,
    },
    {
      title: accountT("account.membershipInfo"),
      id: "membership-info",
      component: MembershipInfo,
    },
    settings.api_tokens_enabled &&
      canCreateTokens &&
      ff.isActive(ff.FF_AUTH_TOKENS) && {
        title: accountT("account.personalAccessToken"),
        id: "personal-access-token",
        component: PersonalJWTToken,
        description: PersonalAccessTokenDescription,
      },
    settings.legacy_api_tokens_enabled &&
      canCreateTokens && {
        title: ff.isActive(ff.FF_AUTH_TOKENS) ? accountT("account.legacyToken") : accountT("account.accessToken"),
        id: "legacy-token",
        component: PersonalAccessToken,
        description: PersonalAccessTokenDescription,
      },
  ].filter(Boolean) as SectionType[];
};
