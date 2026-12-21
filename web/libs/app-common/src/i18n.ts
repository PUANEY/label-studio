import { registerStrings, useI18n } from "@humansignal/core/lib/i18n";

export const appCommonStrings = {
  "account.profile": { "zh-CN": "个人资料", "en-US": "Profile" },
  "account.hotkeys": { "zh-CN": "快捷键", "en-US": "Hotkeys" },
  "account.hotkeys_beta": { "zh-CN": "测试版", "en-US": "Beta" },
  "account.hotkeys_description": {
    "zh-CN": "自定义键盘快捷键以提高工作效率。点击任意快捷键即可设置最适合你的组合键。",
    "en-US":
      "Customize your keyboard shortcuts to speed up your workflow. Click on any hotkey below to assign a new key combination that works best for you.",
  },
  "account.project_override": { "zh-CN": "项目覆盖：{project}", "en-US": "Project override for {project}" },
  "account.project_override_hint": {
    "zh-CN": "仅当快捷键与账号默认值不同时，才会在此项目中生效。",
    "en-US": "Only shortcuts that differ from your account defaults apply while you work in this project.",
  },
  "account.import": { "zh-CN": "导入", "en-US": "Import" },
  "account.export": { "zh-CN": "导出", "en-US": "Export" },
  "account.reset_defaults": { "zh-CN": "恢复默认设置", "en-US": "Reset to Defaults" },
  "account.project_unavailable": { "zh-CN": "项目不可用", "en-US": "Project unavailable" },
  "account.project_access_lost": {
    "zh-CN": "你已无法访问此项目",
    "en-US": "You no longer have access to this project",
  },
  "account.no_hotkeys": { "zh-CN": "此分组没有快捷键", "en-US": "No hotkeys in this section" },
  "account.save": { "zh-CN": "保存", "en-US": "Save" },
  "account.discard_title": { "zh-CN": "放弃未保存的快捷键修改？", "en-US": "Discard unsaved hotkey changes?" },
  "account.discard_body": {
    "zh-CN": "切换快捷键范围会放弃未保存的修改。",
    "en-US": "Changing hotkey scope will discard your unsaved changes.",
  },
  "account.discard": { "zh-CN": "放弃修改", "en-US": "Discard Changes" },
  "account.hotkeys_for": { "zh-CN": "快捷键范围", "en-US": "Hotkeys for" },
  "account.select_scope": { "zh-CN": "选择快捷键范围", "en-US": "Select hotkey scope" },
  "account.account_defaults": { "zh-CN": "账号默认值（所有项目）", "en-US": "Account defaults (all projects)" },
  "account.search_projects": { "zh-CN": "搜索项目", "en-US": "Search projects" },
  "account.no_projects": { "zh-CN": "没有找到可访问的项目", "en-US": "No accessible projects found" },
  "account.import_title": { "zh-CN": "导入快捷键", "en-US": "Import Hotkeys" },
  "account.import_error": { "zh-CN": "导入错误", "en-US": "Import Error" },
  "account.import_cancel": { "zh-CN": "取消", "en-US": "Cancel" },
  "account.import_submit": { "zh-CN": "导入快捷键", "en-US": "Import Hotkeys" },
  "account.import_instructions": {
    "zh-CN": "在下方粘贴导出的快捷键 JSON。这会替换当前快捷键，请确认 JSON 包含带必填字段的快捷键对象数组。",
    "en-US":
      "Paste your exported hotkeys JSON below. This will replace your current hotkeys. Make sure the JSON contains an array of hotkey objects with the required fields.",
  },
  "account.hotkeys_json": { "zh-CN": "快捷键 JSON", "en-US": "Hotkeys JSON" },
  "account.record_shortcut": { "zh-CN": "点击录制键盘快捷键", "en-US": "Click to record keyboard shortcut" },
  "account.press_keys": { "zh-CN": "请按下快捷键…", "en-US": "Press keys now..." },
  "account.click_set_shortcut": { "zh-CN": "点击设置快捷键", "en-US": "Click to set shortcut" },
  "account.apply": { "zh-CN": "应用", "en-US": "Apply" },
  "account.reset_confirm_title": { "zh-CN": "恢复快捷键默认设置？", "en-US": "Reset Hotkeys to Defaults?" },
  "account.reset_project_title": { "zh-CN": "恢复项目快捷键覆盖？", "en-US": "Reset Project Hotkey Override?" },
  "account.reset_confirm_body": {
    "zh-CN": "确定要将所有快捷键和设置恢复为默认值吗？此操作无法撤销。",
    "en-US":
      "Are you sure you want to reset all hotkeys and settings to their default values? This action cannot be undone.",
  },
  "account.reset_project_body": {
    "zh-CN": "确定只恢复此项目的快捷键覆盖吗？账号默认值和其他项目不会改变。",
    "en-US":
      "Are you sure you want to reset only this project's hotkey override? Your account defaults and other projects will not be changed.",
  },
  "account.reset_project": { "zh-CN": "恢复项目覆盖", "en-US": "Reset Project Override" },
  "account.hotkeys_reset": {
    "zh-CN": "所有快捷键和设置已恢复默认并保存",
    "en-US": "All hotkeys and settings have been reset to defaults and saved",
  },
  "account.project_hotkeys_reset": {
    "zh-CN": "此项目的快捷键覆盖已恢复并保存",
    "en-US": "This project's hotkey override has been reset and saved",
  },
  "account.hotkeys_exported": { "zh-CN": "快捷键导出成功", "en-US": "Hotkeys exported successfully" },
  "account.hotkeys_imported": { "zh-CN": "快捷键导入成功", "en-US": "Hotkeys imported successfully" },
  "account.unknown_error": { "zh-CN": "未知错误", "en-US": "Unknown error" },
  "account.auth_required": { "zh-CN": "需要登录", "en-US": "Authentication required" },
  "account.network_error": { "zh-CN": "网络错误，请检查连接", "en-US": "Network error - please check your connection" },
  "account.server_error": { "zh-CN": "服务器错误，请稍后重试", "en-US": "Server error - please try again later" },
  "account.hotkey_updated": { "zh-CN": "快捷键已更新", "en-US": "Hotkey updated" },
  "account.customize_project": { "zh-CN": "自定义此项目的快捷键", "en-US": "Customize for this project" },
  "account.customize": { "zh-CN": "自定义快捷键", "en-US": "Customize hotkeys" },
  "account.disabled": { "zh-CN": "已停用", "en-US": "Disabled" },
  "account.view_shortcuts": {
    "zh-CN": "查看所有可用的键盘快捷键。",
    "en-US": "View all available keyboard shortcuts.",
  },
  "account.keyboard_shortcuts": { "zh-CN": "键盘快捷键", "en-US": "Keyboard Shortcuts" },
} as const;

registerStrings(appCommonStrings);
export { useI18n };
