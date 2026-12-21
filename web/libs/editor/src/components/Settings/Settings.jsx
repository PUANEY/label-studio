import React, { useMemo } from "react";
import { Table, Tabs } from "antd";
import { observer } from "mobx-react";

import { useI18n } from "../../i18n";
import { hasString } from "@humansignal/core/lib/i18n";
import { Hotkey } from "../../core/Hotkey";

import "./Settings.prefix.css";
import { cn } from "../../utils/bem";

import EditorSettings from "../../core/settings/editorsettings";
import * as TagSettings from "./TagSettings";
import { ModalWindow, Toggle, Typography } from "@humansignal/ui";
import { ff, isAnnotatorRole } from "@humansignal/core";
import { getProjectHotkeysSettingsPath, getProjectIdFromPathname } from "@humansignal/core/lib/utils/hotkeysProject";

const HotkeysDescription = () => {
  const { t } = useI18n();
  const projectId = getProjectIdFromPathname(window.location.pathname);
  const customizationPath = projectId ? getProjectHotkeysSettingsPath(projectId) : "/user/account/hotkeys";
  const columns = [
    { title: t("editor.settings.col_shortcut"), dataIndex: "combo", key: "combo" },
    { title: t("editor.settings.col_description"), dataIndex: "descr", key: "descr" },
  ];

  const keyNamespaces = Hotkey.namespaces();

  const getData = (descr) =>
    Object.keys(descr)
      .filter((k) => descr[k])
      .map((k) => ({
        key: k,
        combo: k.split(",").map((keyGroup) => {
          return (
            <div className={cn("keys").elem("key-group").toClassName()} key={keyGroup}>
              {keyGroup
                .trim()
                .split("+")
                .map((k) => (
                  <kbd className={cn("keys").elem("key").toClassName()} key={k}>
                    {k}
                  </kbd>
                ))}
            </div>
          );
        }),
        descr: descr[k],
      }));

  return (
    <div className={cn("keys").toClassName()}>
      <Tabs size="small">
        {Object.entries(keyNamespaces).map(([ns, data]) => {
          if (Object.keys(data.descriptions).length === 0) {
            return null;
          }
          return (
            <Tabs.TabPane key={ns} tab={data.description ?? ns}>
              <Table columns={columns} dataSource={getData(data.descriptions)} size="small" />
            </Tabs.TabPane>
          );
        })}
      </Tabs>
      <Typography
        as="a"
        variant="body"
        size="small"
        href={customizationPath}
        className="text-primary-content hover:underline hover:text-primary-content-hover"
      >
        {t(projectId ? "editor.settings.project_hotkeys" : "editor.settings.customize_hotkeys")}
      </Typography>
    </div>
  );
};

const newUI = { newUI: true };

const editorSettingsKeys = Object.keys(EditorSettings).filter((key) => {
  const flag = EditorSettings[key].flag;
  return flag ? ff.isActive(flag) : true;
});

const enableTooltipsIndex = editorSettingsKeys.indexOf("enableTooltips");
const enableLabelTooltipsIndex = editorSettingsKeys.indexOf("enableLabelTooltips");

// swap these in the array (new UI order)
const tmp = editorSettingsKeys[enableTooltipsIndex];

editorSettingsKeys[enableTooltipsIndex] = editorSettingsKeys[enableLabelTooltipsIndex];
editorSettingsKeys[enableLabelTooltipsIndex] = tmp;

const SettingsTag = ({ children }) => {
  return <div className={cn("settings-tag").toClassName()}>{children}</div>;
};

const GeneralSettings = observer(({ store }) => {
  const { t } = useI18n();
  const verticalLabel = t("editor.settings.vertical_annotations");
  const showVerticalLayoutToggle =
    ff.isActive(ff.FF_FIT_ANNOTATIONS_VERTICAL_LAYOUT) && store.hasInterface("annotations:tabs") && !isAnnotatorRole();
  const isVerticalLayout = store.settings.annotationsListLayout === "vertical";

  return (
    <div className={cn("settings").mod(newUI).toClassName()}>
      {editorSettingsKeys.map((obj, index) => {
        const key = `editor.settings.${obj}`;
        const setting = EditorSettings[obj];
        const title = hasString(key) ? t(key) : setting.newUI.title;
        return (
          <label className={cn("settings").elem("field").toClassName()} key={index}>
            <>
              <div className={cn("settings__label").toClassName()}>
                <div className={cn("settings__label").elem("title").toClassName()}>
                  {title}
                  {setting.newUI.tags?.split(",").map((tag) => (
                    <SettingsTag key={tag}>
                      {tag === "Text Tag"
                        ? t("editor.settings.text_tag")
                        : tag === "Image Tag"
                          ? t("editor.settings.image_tag")
                          : tag}
                    </SettingsTag>
                  ))}
                </div>
                <div className={cn("settings__label").elem("description").toClassName()}>
                  {hasString(`${key}_hint`) ? t(`${key}_hint`) : setting.newUI.description}
                </div>
              </div>
              <Toggle
                key={index}
                checked={store.settings[obj]}
                onChange={store.settings[EditorSettings[obj].onChangeEvent]}
                description={title}
              />
            </>
          </label>
        );
      })}
      {showVerticalLayoutToggle && (
        <label className={cn("settings").elem("field").toClassName()}>
          <div className={cn("settings__label").toClassName()}>
            <div className={cn("settings__label").elem("title").toClassName()}>{verticalLabel}</div>
            <div className={cn("settings__label").elem("description").toClassName()}>
              {t("editor.settings.vertical_annotations_hint")}
            </div>
          </div>
          <Toggle
            checked={isVerticalLayout}
            onChange={(event) =>
              store.settings.setAnnotationsListLayout(event.target.checked ? "vertical" : "horizontal")
            }
            description={verticalLabel}
            aria-label={verticalLabel}
            data-testid="annotations-list-layout-toggle"
          />
        </label>
      )}
    </div>
  );
});

const Settings = {
  General: { name: "editor.settings.tab_general", component: GeneralSettings },
  Hotkeys: { name: "editor.settings.tab_hotkeys", component: HotkeysDescription },
};

const DEFAULT_ACTIVE = Object.keys(Settings)[0];

export default observer(({ store }) => {
  const { t } = useI18n();
  const availableSettings = useMemo(() => {
    const availableTags = Object.values(store.annotationStore.names.toJSON());
    const settingsScreens = Object.values(TagSettings);

    return availableTags.reduce((res, tagName) => {
      const tagType = store.annotationStore.names.get(tagName).type;
      const settings = settingsScreens.find(({ tagName }) => tagName.toLowerCase() === tagType.toLowerCase());

      if (settings) res.push(settings);

      return res;
    }, []);
  }, []);

  // ModalWindow's body is p-0 so the tab bar runs edge to edge; each pane adds its own padding.
  const paneProps = (key) => ({ className: "px-wide pb-wide", "data-testid": `editor-settings-tab-pane-${key}` });

  const settingsTabs = (
    <Tabs defaultActiveKey={DEFAULT_ACTIVE}>
      {Object.entries(Settings).map(([key, { name, component }]) => (
        <Tabs.TabPane tab={t(name)} key={key}>
          <div {...paneProps(key)}>{React.createElement(component, { store })}</div>
        </Tabs.TabPane>
      ))}
      {availableSettings.map((Page) => (
        <Tabs.TabPane tab={t(Page.title)} key={Page.tagName}>
          <div {...paneProps(Page.tagName)}>
            <Page store={store} />
          </div>
        </Tabs.TabPane>
      ))}
    </Tabs>
  );

  return (
    <ModalWindow
      className={cn("settings-modal").toClassName()}
      open={store.showingSettings}
      onOpenChange={(open) => {
        if (!open && store.showingSettings) store.toggleSettings();
      }}
      title={t("editor.settings.modal_title")}
      size="large"
      contentClassName="max-w-[568px]"
      bodyClassName="min-h-0 p-0"
      dataTestId="editor-settings-modal"
    >
      {settingsTabs}
    </ModalWindow>
  );
});
