import { Avatar as AntAvatar, Button, Divider, Popover } from "antd5";
import {
  CheckOutlined,
  DesktopOutlined,
  GlobalOutlined,
  LeftOutlined,
  LogoutOutlined,
  RightOutlined,
  UserOutlined,
} from "ant-design-icons5";
import { KeyboardIcon, MoonIcon, SunIcon } from "@phosphor-icons/react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useToast, ToastType } from "@humansignal/ui";
import { pages } from "@humansignal/app-common";
import { HotkeyHelpDialog } from "@humansignal/app-common/pages/AccountSettings/sections/Hotkeys/Help";
import { useAuth } from "@humansignal/core/providers/AuthProvider";
import { userDisplayName } from "@humansignal/core/lib/utils/helpers";
import { absoluteURL } from "../../utils/helpers";
import { useUpdatePreferences } from "../api/hooks";
import { useErrorMessage } from "../components/StateViews";
import { useI18n } from "../i18n";
import { useTheme } from "../theme";
import type { Locale, ThemePreference } from "../types";
import styles from "./shell.module.css";

const HOTKEY_HELP_SECTIONS = [
  "annotation",
  "data_manager",
  "regions",
  "tools",
  "audio",
  "video",
  "timeseries",
  "image_gallery",
];
const THEME_OPTIONS = [
  { value: "light", icon: SunIcon },
  { value: "dark", icon: MoonIcon },
  { value: "system", icon: DesktopOutlined },
] as const;
const LOCALE_OPTIONS: Locale[] = ["zh-CN", "en-US"];

export const AccountMenu = () => {
  const { t, locale, setLocale } = useI18n();
  const { preference, setPreference } = useTheme();
  const { user } = useAuth();
  const { pathname } = useLocation();
  const updatePreferences = useUpdatePreferences();
  const toast = useToast();
  const errorMessage = useErrorMessage();
  const [openedOn, setOpenedOn] = useState<string>();
  const [view, setView] = useState<"root" | "theme" | "language">("root");
  const [hotkeysOpen, setHotkeysOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const popupRef = useRef<HTMLElement>(null);
  const focusPopup = useCallback((visible: boolean) => {
    if (visible) popupRef.current?.focus({ preventScroll: true });
  }, []);
  const opened = openedOn === pathname;
  const close = (restoreFocus = true) => {
    setOpenedOn(undefined);
    setView("root");
    if (restoreFocus) triggerRef.current?.focus();
  };

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "?" || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target && (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))) return;
      event.preventDefault();
      setOpenedOn(undefined);
      setView("root");
      setHotkeysOpen(true);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const persist = (patch: { theme?: ThemePreference; locale?: Locale }) => {
    updatePreferences.mutate(patch, {
      onError: (error) => toast?.show({ message: errorMessage(error), type: ToastType.error }),
    });
  };
  const logout = () => {
    const form = document.getElementById("logout-form") as HTMLFormElement | null;
    if (form) form.submit();
    else if (import.meta.env.DEV) window.location.href = absoluteURL("/logout");
  };
  const displayName = user ? userDisplayName(user) : "";
  const initials = displayName ? Array.from(displayName).slice(0, 2).join("").toUpperCase() : "";
  const ThemeIcon = THEME_OPTIONS.find(({ value }) => value === preference)?.icon ?? DesktopOutlined;

  const menu = (
    <section
      className={styles.account}
      ref={popupRef}
      tabIndex={-1}
      aria-label={t("shell.account")}
      role="group"
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.stopPropagation();
          close();
        }
      }}
    >
      {view === "root" ? (
        <>
          <Link
            className={`${styles.accountRow} ${styles.accountLink}`}
            to={pages.AccountSettingsPage.path}
            data-external
            onClick={() => close(false)}
          >
            <UserOutlined /> <span>{t("shell.account")}</span>
          </Link>
          <Divider className={styles.accountDivider} />
          <Button
            type="text"
            className={styles.accountRow}
            icon={<ThemeIcon />}
            data-testid="mzs-account-theme"
            onClick={() => setView("theme")}
          >
            <span>{t("shell.theme")}</span>
            <RightOutlined className={styles.accountEnd} />
          </Button>
          <Button
            type="text"
            className={styles.accountRow}
            icon={<GlobalOutlined />}
            data-testid="mzs-account-language"
            onClick={() => setView("language")}
          >
            <span>{t("shell.language")}</span>
            <RightOutlined className={styles.accountEnd} />
          </Button>
          <Button
            type="text"
            className={styles.accountRow}
            icon={<KeyboardIcon />}
            data-testid="mzs-account-hotkeys"
            onClick={() => {
              close();
              setHotkeysOpen(true);
            }}
          >
            {t("shell.hotkeys")}
          </Button>
          <Divider className={styles.accountDivider} />
          <Button
            type="text"
            className={styles.accountRow}
            icon={<LogoutOutlined />}
            data-testid="mzs-account-logout"
            onClick={logout}
          >
            {t("shell.logout")}
          </Button>
        </>
      ) : (
        <>
          <Button
            autoFocus
            type="text"
            className={styles.accountRow}
            icon={<LeftOutlined />}
            data-testid="mzs-account-back"
            onClick={() => setView("root")}
          >
            {t("common.back")}
          </Button>
          <Divider className={styles.accountDivider} />
          {view === "theme"
            ? THEME_OPTIONS.map(({ value, icon: Icon }) => (
                <Button
                  type="text"
                  className={styles.accountRow}
                  icon={<Icon />}
                  key={value}
                  data-testid={`mzs-theme-${value}`}
                  aria-pressed={preference === value}
                  onClick={() => {
                    setPreference(value);
                    persist({ theme: value });
                    close();
                  }}
                >
                  <span>{t(`shell.theme.${value}`)}</span>
                  {preference === value && <CheckOutlined className={styles.accountEnd} />}
                </Button>
              ))
            : LOCALE_OPTIONS.map((value) => (
                <Button
                  type="text"
                  className={styles.accountRow}
                  icon={<GlobalOutlined />}
                  key={value}
                  data-testid={`mzs-locale-${value}`}
                  aria-pressed={locale === value}
                  onClick={() => {
                    setLocale(value);
                    persist({ locale: value });
                    close();
                  }}
                >
                  <span>{t(`shell.language.${value}`)}</span>
                  {locale === value && <CheckOutlined className={styles.accountEnd} />}
                </Button>
              ))}
        </>
      )}
    </section>
  );

  return (
    <>
      <Popover
        placement="bottomRight"
        trigger="click"
        open={opened}
        onOpenChange={(next) => {
          if (next) {
            setView("root");
            setOpenedOn(pathname);
          } else close(false);
        }}
        content={menu}
        afterOpenChange={focusPopup}
        destroyOnHidden
      >
        <Button
          ref={triggerRef}
          type="text"
          className={styles.avatarButton}
          aria-label={t("shell.account")}
          aria-expanded={opened}
          data-testid="mzs-account-trigger"
          title={user?.email}
          onKeyDown={(event) => {
            if (event.key === "Escape" && opened) close();
          }}
        >
          <AntAvatar
            size={32}
            src={user?.avatar || undefined}
            icon={initials ? undefined : <UserOutlined />}
            className={styles.avatar}
          >
            {initials}
          </AntAvatar>
        </Button>
      </Popover>
      <HotkeyHelpDialog open={hotkeysOpen} onOpenChange={setHotkeysOpen} sections={HOTKEY_HELP_SECTIONS} />
    </>
  );
};
