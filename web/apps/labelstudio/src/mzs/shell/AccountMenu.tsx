/**
 * 账号菜单：账号与设置 / 主题 / 语言 / 快捷键说明 / 退出登录（对照截图 16）。
 * 主题与语言先写本地快照（即时生效、不闪回），再 PATCH /me/preferences 同步账户。
 */

import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Avatar, Button, Dropdown, useToast, ToastType, type DropdownRef } from "@humansignal/ui";
import {
  CaretLeftIcon,
  CaretRightIcon,
  CheckIcon,
  GlobeIcon,
  KeyboardIcon,
  MonitorIcon,
  MoonIcon,
  SignOutIcon,
  SunIcon,
  UserCircleIcon,
} from "@phosphor-icons/react";
import { pages } from "@humansignal/app-common";
import { HotkeyHelpDialog } from "@humansignal/app-common/pages/AccountSettings/sections/Hotkeys/Help";
import { useAuth } from "@humansignal/core/providers/AuthProvider";
import { Menu } from "../components/Menu";
import { absoluteURL } from "../../utils/helpers";
import { useUpdatePreferences } from "../api/hooks";
import { useErrorMessage } from "../components/StateViews";
import { useI18n } from "../i18n";
import { useTheme } from "../theme";
import type { Locale, ThemePreference } from "../types";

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

type MenuView = "root" | "theme" | "language";

const THEME_OPTIONS: { value: ThemePreference; icon: typeof SunIcon }[] = [
  { value: "light", icon: SunIcon },
  { value: "dark", icon: MoonIcon },
  { value: "system", icon: MonitorIcon },
];

const LOCALE_OPTIONS: Locale[] = ["zh-CN", "en-US"];

const activate = (handler: () => void) => (event: KeyboardEvent) => {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    handler();
  }
};

export const AccountMenu = () => {
  const { t, locale, setLocale } = useI18n();
  const { preference, setPreference } = useTheme();
  const { user, isLoading } = useAuth();
  const updatePreferences = useUpdatePreferences();
  const toast = useToast();
  const errorMessage = useErrorMessage();
  const [opened, setOpened] = useState(false);
  const [view, setView] = useState<MenuView>("root");
  const [hotkeysOpen, setHotkeysOpen] = useState(false);
  const dropdownRef = useRef<DropdownRef>(null);

  useEffect(() => {
    if (!opened) setView("root");
  }, [opened]);

  // 全局快捷键：在非输入焦点下按 ? 打开快捷键说明。
  useEffect(() => {
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key !== "?" || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target && (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))) return;
      event.preventDefault();
      setHotkeysOpen(true);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const persist = (patch: { theme?: ThemePreference; locale?: Locale }) => {
    updatePreferences.mutate(patch, {
      onError: (error) => {
        toast?.show({ message: errorMessage(error), type: ToastType.error });
      },
    });
  };

  const logout = () => {
    const form = document.getElementById("logout-form") as HTMLFormElement | null;
    if (form) {
      form.submit();
      return;
    }
    window.location.href = absoluteURL("/logout");
  };

  const itemProps = (handler: () => void) => ({
    role: "menuitem" as const,
    tabIndex: 0,
    onClick: handler,
    onKeyDown: activate(handler),
  });

  const close = () => dropdownRef.current?.close();

  const rootView = (
    <Menu closeDropdownOnItemClick={false}>
      <Menu.Item
        icon={<UserCircleIcon />}
        label={t("shell.account")}
        to={pages.AccountSettingsPage.path}
        onClick={close}
      />
      <Menu.Divider />
      <Menu.Item
        icon={preference === "dark" ? <MoonIcon /> : preference === "light" ? <SunIcon /> : <MonitorIcon />}
        {...itemProps(() => setView("theme"))}
        aria-haspopup="menu"
        aria-expanded={view === "theme"}
        data-testid="mzs-account-theme"
      >
        <span className="flex-1">{t("shell.theme")}</span>
        <CaretRightIcon className="w-4 h-4" />
      </Menu.Item>
      <Menu.Item
        icon={<GlobeIcon />}
        {...itemProps(() => setView("language"))}
        aria-haspopup="menu"
        aria-expanded={view === "language"}
        data-testid="mzs-account-language"
      >
        <span className="flex-1">{t("shell.language")}</span>
        <CaretRightIcon className="w-4 h-4" />
      </Menu.Item>
      <Menu.Item icon={<KeyboardIcon />} {...itemProps(() => setHotkeysOpen(true))} data-testid="mzs-account-hotkeys">
        {t("shell.hotkeys")}
      </Menu.Item>
      <Menu.Divider />
      <Menu.Item icon={<SignOutIcon />} {...itemProps(logout)} data-testid="mzs-account-logout">
        {t("shell.logout")}
      </Menu.Item>
    </Menu>
  );

  const themeView = (
    <Menu closeDropdownOnItemClick={false}>
      <Menu.Item icon={<CaretLeftIcon />} {...itemProps(() => setView("root"))} data-testid="mzs-account-back">
        {t("common.back")}
      </Menu.Item>
      <Menu.Divider />
      {THEME_OPTIONS.map(({ value, icon: Icon }) => (
        <Menu.Item
          key={value}
          icon={<Icon />}
          active={preference === value}
          {...itemProps(() => {
            setPreference(value);
            persist({ theme: value });
            close();
          })}
          data-testid={`mzs-theme-${value}`}
        >
          <span className="flex-1">{t(`shell.theme.${value}`)}</span>
          {preference === value && <CheckIcon className="w-4 h-4" />}
        </Menu.Item>
      ))}
    </Menu>
  );

  const languageView = (
    <Menu closeDropdownOnItemClick={false}>
      <Menu.Item icon={<CaretLeftIcon />} {...itemProps(() => setView("root"))} data-testid="mzs-account-back">
        {t("common.back")}
      </Menu.Item>
      <Menu.Divider />
      {LOCALE_OPTIONS.map((value) => (
        <Menu.Item
          key={value}
          icon={<GlobeIcon />}
          active={locale === value}
          {...itemProps(() => {
            setLocale(value);
            persist({ locale: value });
            close();
          })}
          data-testid={`mzs-locale-${value}`}
        >
          <span className="flex-1">{t(`shell.language.${value}`)}</span>
          {locale === value && <CheckIcon className="w-4 h-4" />}
        </Menu.Item>
      ))}
    </Menu>
  );

  return (
    <>
      <Dropdown.Trigger
        ref={dropdownRef}
        alignment="bottom-right"
        onToggle={setOpened}
        content={
          <div className="w-60 max-w-[90vw] py-tight text-sm">
            {view === "theme" ? themeView : view === "language" ? languageView : rootView}
          </div>
        }
      >
        <div title={user?.email ?? undefined}>
          <Button
            variant="neutral"
            look="ghost"
            aria-label={`${opened ? t("common.close") : t("shell.account")}`}
            aria-haspopup="menu"
            aria-expanded={opened}
            data-testid="mzs-account-trigger"
          >
            <Avatar size="large" user={user} isInProgress={isLoading} />
          </Button>
        </div>
      </Dropdown.Trigger>

      <HotkeyHelpDialog open={hotkeysOpen} onOpenChange={setHotkeysOpen} sections={HOTKEY_HELP_SECTIONS} />
    </>
  );
};
