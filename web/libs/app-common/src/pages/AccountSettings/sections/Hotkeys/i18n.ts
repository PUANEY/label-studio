import { getLocale, subscribeLocale, type Locale } from "@humansignal/core/lib/i18n";
import { useCallback, useSyncExternalStore } from "react";
import type { Hotkey, Section } from "./utils";

type BilingualText = { "zh-CN": string; "en-US": string };

const sectionTranslations: Record<string, BilingualText> = {
  annotation: { "zh-CN": "标注操作", "en-US": "Annotation Actions" },
  data_manager: { "zh-CN": "数据管理", "en-US": "Data Manager" },
  regions: { "zh-CN": "区域管理", "en-US": "Region Management" },
  tools: { "zh-CN": "工具", "en-US": "Tools" },
  audio: { "zh-CN": "音频控制", "en-US": "Audio Controls" },
  video: { "zh-CN": "视频控制", "en-US": "Video Controls" },
  timeseries: { "zh-CN": "时间序列控制", "en-US": "Time Series Controls" },
  image_gallery: { "zh-CN": "图像集导航", "en-US": "Image Gallery Navigation" },
  paragraphs: { "zh-CN": "段落导航", "en-US": "Paragraph Navigation" },
};

const sectionDescriptions: Record<string, BilingualText> = {
  annotation: {
    "zh-CN": "提交、跳过、撤销和重做等常用标注操作的快捷键",
    "en-US": "Shortcuts for common annotation tasks like submit, skip, undo and redo",
  },
  data_manager: {
    "zh-CN": "在项目数据管理器中导航和管理任务的快捷键",
    "en-US": "Shortcuts for navigating and managing tasks in Project's Data Manager",
  },
  regions: {
    "zh-CN": "创建、选择和操作标注区域的快捷键",
    "en-US": "Shortcuts for creating, selecting and manipulating annotation regions",
  },
  tools: {
    "zh-CN": "标注图像时控制工具面板的快捷键",
    "en-US": "Shortcuts for controlling tools panel when labeling images",
  },
  audio: { "zh-CN": "控制音频播放和导航的快捷键", "en-US": "Shortcuts for controlling audio playback and navigation" },
  video: { "zh-CN": "控制视频播放和导航的快捷键", "en-US": "Shortcuts for controlling video playback and navigation" },
  timeseries: {
    "zh-CN": "调整时间序列数据区域的快捷键",
    "en-US": "Shortcuts for manipulating time series data regions",
  },
  image_gallery: {
    "zh-CN": "在多图任务中浏览图像的快捷键",
    "en-US": "Shortcuts for navigating between images in multi-image tasks",
  },
  paragraphs: {
    "zh-CN": "在段落或对话视图中浏览短语和区域的快捷键",
    "en-US": "Shortcuts for navigating phrases and regions in paragraph/dialogue view",
  },
};

const actionTranslations: Record<string, { label: BilingualText; description: BilingualText }> = {
  "annotation:submit": {
    label: { "zh-CN": "提交标注", "en-US": "Submit Annotation" },
    description: { "zh-CN": "提交当前标注", "en-US": "Submit the current annotation" },
  },
  "annotation:skip": {
    label: { "zh-CN": "跳过任务 / 拒绝（默认）", "en-US": "Skip Task / Reject (default)" },
    description: {
      "zh-CN": "跳过当前任务，或使用项目默认选项拒绝",
      "en-US": "Skip the current task, or reject with the project's default option",
    },
  },
  "annotation:reject-remove": {
    label: { "zh-CN": "拒绝：无需返工", "en-US": "Reject: No Rework" },
    description: { "zh-CN": "拒绝且不发送返工", "en-US": "Reject without sending for rework" },
  },
  "annotation:reject-requeue": {
    label: { "zh-CN": "拒绝：退回原标注员", "en-US": "Reject: Return to Same Annotator" },
    description: {
      "zh-CN": "拒绝并退回原标注员返工",
      "en-US": "Reject and send back to the original annotator for rework",
    },
  },
  "annotation:reject-redistribute": {
    label: { "zh-CN": "拒绝：转给其他标注员", "en-US": "Reject: Pass to Another Annotator" },
    description: { "zh-CN": "拒绝并转给其他标注员", "en-US": "Reject and send to a different annotator" },
  },
  "annotation:undo": {
    label: { "zh-CN": "撤销", "en-US": "Undo" },
    description: { "zh-CN": "撤销上一步操作", "en-US": "Undo last action" },
  },
  "annotation:redo": {
    label: { "zh-CN": "重做", "en-US": "Redo" },
    description: { "zh-CN": "重做已撤销的操作", "en-US": "Redo previously undone action" },
  },
  "annotation:toggle-auto-annotation": {
    label: { "zh-CN": "切换自动标注", "en-US": "Toggle Auto-Annotation" },
    description: { "zh-CN": "开启或关闭自动标注", "en-US": "Turn Auto-Annotation on or off" },
  },
  "dm.focus-previous": {
    label: { "zh-CN": "聚焦上一个任务", "en-US": "Focus Previous Task" },
    description: { "zh-CN": "将焦点移到上一个任务", "en-US": "Move focus to the previous task" },
  },
  "dm.focus-next": {
    label: { "zh-CN": "聚焦下一个任务", "en-US": "Focus Next Task" },
    description: { "zh-CN": "将焦点移到下一个任务", "en-US": "Move focus to the next task" },
  },
  "dm.close-labeling": {
    label: { "zh-CN": "聚焦已关闭任务", "en-US": "Focus Closed Task" },
    description: { "zh-CN": "聚焦已关闭任务列", "en-US": "Focus on the closed task column" },
  },
  "dm.open-labeling": {
    label: { "zh-CN": "聚焦未关闭任务", "en-US": "Focus Open Task" },
    description: { "zh-CN": "聚焦未关闭任务列", "en-US": "Focus on the open task column" },
  },
  "dm.toggle-bulk-sidebar-minimization": {
    label: { "zh-CN": "切换批量操作侧栏", "en-US": "Toggle Bulk Sidebar" },
    description: { "zh-CN": "收起或展开批量操作侧栏", "en-US": "Minimize or expand bulk actions sidebar" },
  },
  "region:delete-all": {
    label: { "zh-CN": "删除所有区域", "en-US": "Delete All Regions" },
    description: { "zh-CN": "移除所有区域", "en-US": "Remove all regions" },
  },
  "region:focus": {
    label: { "zh-CN": "聚焦第一个区域", "en-US": "Focus First Region" },
    description: { "zh-CN": "将焦点移到第一个可聚焦区域", "en-US": "Move focus to the first focusable region" },
  },
  "region:relation": {
    label: { "zh-CN": "创建区域关系", "en-US": "Create Region Relation" },
    description: { "zh-CN": "在选中的区域之间创建关系", "en-US": "Create a relation between selected regions" },
  },
  "region:visibility": {
    label: { "zh-CN": "切换区域可见性", "en-US": "Toggle Region Visibility" },
    description: { "zh-CN": "显示或隐藏选中的区域", "en-US": "Show or hide the selected region" },
  },
  "region:visibility-all": {
    label: { "zh-CN": "切换所有区域可见性", "en-US": "Toggle All Region Visibility" },
    description: { "zh-CN": "显示或隐藏所有区域", "en-US": "Show or hide all regions" },
  },
  "region:lock": {
    label: { "zh-CN": "锁定区域", "en-US": "Lock Region" },
    description: { "zh-CN": "锁定或解锁选中的区域", "en-US": "Lock or unlock the selected region" },
  },
  "region:meta": {
    label: { "zh-CN": "编辑区域元数据", "en-US": "Edit Region Metadata" },
    description: { "zh-CN": "编辑选中区域的元数据", "en-US": "Edit metadata for selected region" },
  },
  "region:unselect": {
    label: { "zh-CN": "取消选择区域", "en-US": "Unselect Region" },
    description: { "zh-CN": "取消选择当前区域", "en-US": "Deselect the currently selected region" },
  },
  "region:exit": {
    label: { "zh-CN": "退出区域模式", "en-US": "Exit Region Mode" },
    description: { "zh-CN": "退出关系模式并取消选择区域", "en-US": "Exit relation mode and unselect region" },
  },
  "region:delete": {
    label: { "zh-CN": "删除选中区域", "en-US": "Delete Selected Region" },
    description: { "zh-CN": "删除当前选中的区域", "en-US": "Delete currently selected region" },
  },
  "region:cycle": {
    label: { "zh-CN": "循环浏览区域", "en-US": "Cycle Regions" },
    description: { "zh-CN": "循环浏览所有区域", "en-US": "Cycle through all regions" },
  },
  "region:duplicate": {
    label: { "zh-CN": "复制区域", "en-US": "Duplicate Region" },
    description: { "zh-CN": "创建选中区域的副本", "en-US": "Create a copy of the selected region" },
  },
  "segment:delete": {
    label: { "zh-CN": "删除片段", "en-US": "Delete Segment" },
    description: { "zh-CN": "删除选中的片段", "en-US": "Delete selected segment" },
  },
  "audio:back": {
    label: { "zh-CN": "后退 1 秒", "en-US": "Rewind 1 Second" },
    description: { "zh-CN": "音频后退 1 秒", "en-US": "Rewind the audio by 1 second" },
  },
  "audio:playpause": {
    label: { "zh-CN": "播放 / 暂停音频", "en-US": "Play / Pause Audio" },
    description: { "zh-CN": "切换音频播放状态", "en-US": "Toggle audio playback" },
  },
  "audio:step-backward": {
    label: { "zh-CN": "向后逐帧", "en-US": "Step Back" },
    description: { "zh-CN": "向后移动一帧", "en-US": "Step back one frame" },
  },
  "audio:step-forward": {
    label: { "zh-CN": "向前逐帧", "en-US": "Step Forward" },
    description: { "zh-CN": "向前移动一帧", "en-US": "Step forward one frame" },
  },
  "audio:zoom-in": {
    label: { "zh-CN": "放大", "en-US": "Zoom In" },
    description: { "zh-CN": "提高波形缩放级别", "en-US": "Increase waveform zoom level" },
  },
  "audio:zoom-out": {
    label: { "zh-CN": "缩小", "en-US": "Zoom Out" },
    description: { "zh-CN": "降低波形缩放级别", "en-US": "Decrease waveform zoom level" },
  },
  "media:playpause": {
    label: { "zh-CN": "播放 / 暂停视频", "en-US": "Play / Pause Video" },
    description: { "zh-CN": "切换视频播放状态", "en-US": "Toggle video playback" },
  },
  "media:step-backward": {
    label: { "zh-CN": "向后逐帧", "en-US": "Step Back" },
    description: { "zh-CN": "向后移动一帧", "en-US": "Step one frame backward" },
  },
  "media:step-forward": {
    label: { "zh-CN": "向前逐帧", "en-US": "Step Forward" },
    description: { "zh-CN": "向前移动一帧", "en-US": "Step one frame forward" },
  },
  "video:keyframe-backward": {
    label: { "zh-CN": "上一个关键帧", "en-US": "Previous Keyframe" },
    description: { "zh-CN": "跳转到上一个关键帧", "en-US": "Jump to previous keyframe" },
  },
  "video:keyframe-forward": {
    label: { "zh-CN": "下一个关键帧", "en-US": "Next Keyframe" },
    description: { "zh-CN": "跳转到下一个关键帧", "en-US": "Jump to next keyframe" },
  },
  "video:backward": {
    label: { "zh-CN": "向后搜索", "en-US": "Seek Backward" },
    description: { "zh-CN": "向后搜索视频", "en-US": "Seek video backward" },
  },
  "video:rewind": {
    label: { "zh-CN": "第一帧", "en-US": "First Frame" },
    description: { "zh-CN": "跳转到第一帧", "en-US": "Jump to first frame" },
  },
  "video:forward": {
    label: { "zh-CN": "向前搜索", "en-US": "Seek Forward" },
    description: { "zh-CN": "向前搜索视频", "en-US": "Seek video forward" },
  },
  "video:fastforward": {
    label: { "zh-CN": "最后一帧", "en-US": "Last Frame" },
    description: { "zh-CN": "跳转到最后一帧", "en-US": "Jump to last frame" },
  },
  "video:hop-backward": {
    label: { "zh-CN": "快速向后跳转", "en-US": "Hop Backward" },
    description: { "zh-CN": "快速向后跳转", "en-US": "Hop backward quickly" },
  },
  "video:hop-forward": {
    label: { "zh-CN": "快速向前跳转", "en-US": "Hop Forward" },
    description: { "zh-CN": "快速向前跳转", "en-US": "Hop forward quickly" },
  },
  "ts:grow-left": {
    label: { "zh-CN": "向左延展", "en-US": "Extend Left" },
    description: { "zh-CN": "将区域向左延展", "en-US": "Extend the region to the left" },
  },
  "ts:grow-right": {
    label: { "zh-CN": "向右延展", "en-US": "Extend Right" },
    description: { "zh-CN": "将区域向右延展", "en-US": "Extend the region to the right" },
  },
  "ts:shrink-left": {
    label: { "zh-CN": "向左收缩", "en-US": "Shrink Left" },
    description: { "zh-CN": "从左侧收缩区域", "en-US": "Shrink the region from the left" },
  },
  "ts:shrink-right": {
    label: { "zh-CN": "向右收缩", "en-US": "Shrink Right" },
    description: { "zh-CN": "从右侧收缩区域", "en-US": "Shrink the region from the right" },
  },
  "ts:grow-left-large": {
    label: { "zh-CN": "大幅向左延展", "en-US": "Extend Left (Large)" },
    description: { "zh-CN": "大幅向左延展区域", "en-US": "Extend region left significantly" },
  },
  "ts:grow-right-large": {
    label: { "zh-CN": "大幅向右延展", "en-US": "Extend Right (Large)" },
    description: { "zh-CN": "大幅向右延展区域", "en-US": "Extend region right significantly" },
  },
  "ts:shrink-left-large": {
    label: { "zh-CN": "大幅向左收缩", "en-US": "Shrink Left (Large)" },
    description: { "zh-CN": "大幅从左侧收缩区域", "en-US": "Shrink region from left significantly" },
  },
  "ts:shrink-right-large": {
    label: { "zh-CN": "大幅向右收缩", "en-US": "Shrink Right (Large)" },
    description: { "zh-CN": "大幅从右侧收缩区域", "en-US": "Shrink region from right significantly" },
  },
  "image:prev": {
    label: { "zh-CN": "上一张图像", "en-US": "Previous Image" },
    description: { "zh-CN": "查看上一张图像", "en-US": "View previous image" },
  },
  "image:next": {
    label: { "zh-CN": "下一张图像", "en-US": "Next Image" },
    description: { "zh-CN": "查看下一张图像", "en-US": "View next image" },
  },
  "tool:zoom-in": {
    label: { "zh-CN": "放大", "en-US": "Zoom In" },
    description: { "zh-CN": "放大图像", "en-US": "Zoom in on the image" },
  },
  "tool:pan-image": {
    label: { "zh-CN": "平移图像", "en-US": "Pan Image" },
    description: { "zh-CN": "平移查看图像", "en-US": "Pan around the image" },
  },
  "tool:zoom-to-fit": {
    label: { "zh-CN": "适合窗口", "en-US": "Zoom to Fit" },
    description: { "zh-CN": "缩放图像以完整显示在视图中", "en-US": "Zoom to fit the full image in view" },
  },
  "tool:zoom-to-actual": {
    label: { "zh-CN": "缩放至 100%", "en-US": "Zoom to 100%" },
    description: { "zh-CN": "缩放至图像实际大小（100%）", "en-US": "Zoom to actual image size (100%)" },
  },
  "tool:zoom-out": {
    label: { "zh-CN": "缩小", "en-US": "Zoom Out" },
    description: { "zh-CN": "缩小图像", "en-US": "Zoom out of the image" },
  },
  "tool:move": {
    label: { "zh-CN": "移动工具", "en-US": "Move Tool" },
    description: { "zh-CN": "选择移动工具以重新定位标注", "en-US": "Select the move tool to reposition annotations" },
  },
  "tool:brush": {
    label: { "zh-CN": "画笔工具", "en-US": "Brush Tool" },
    description: { "zh-CN": "选择画笔工具", "en-US": "Select the brush tool" },
  },
  "tool:ellipse": {
    label: { "zh-CN": "椭圆工具", "en-US": "Ellipse Tool" },
    description: { "zh-CN": "选择椭圆工具", "en-US": "Select the ellipse tool" },
  },
  "tool:eraser": {
    label: { "zh-CN": "橡皮擦工具", "en-US": "Eraser Tool" },
    description: { "zh-CN": "选择橡皮擦工具", "en-US": "Select the eraser tool" },
  },
  "tool:auto-detect": {
    label: { "zh-CN": "自动检测", "en-US": "Auto Detect" },
    description: {
      "zh-CN": "使用自动检测工具自动建议区域",
      "en-US": "Use the auto-detect tool to automatically suggest regions",
    },
  },
  "tool:key-point": {
    label: { "zh-CN": "关键点工具", "en-US": "Key Point Tool" },
    description: { "zh-CN": "选择关键点标注工具", "en-US": "Select the key point annotation tool" },
  },
  "tool:magic-wand": {
    label: { "zh-CN": "魔棒", "en-US": "Magic Wand" },
    description: {
      "zh-CN": "选择用于智能区域选择的魔棒工具",
      "en-US": "Select the magic wand tool for smart region selection",
    },
  },
  "tool:polygon": {
    label: { "zh-CN": "多边形工具", "en-US": "Polygon Tool" },
    description: { "zh-CN": "选择多边形标注工具", "en-US": "Select the polygon annotation tool" },
  },
  "tool:rect": {
    label: { "zh-CN": "矩形工具", "en-US": "Rectangle Tool" },
    description: { "zh-CN": "选择矩形标注工具", "en-US": "Select the rectangle annotation tool" },
  },
  "tool:rect-3point": {
    label: { "zh-CN": "三点矩形", "en-US": "3-Point Rectangle" },
    description: { "zh-CN": "使用三点选择绘制旋转矩形", "en-US": "Draw a rotated rectangle using 3-point selection" },
  },
  "tool:rotate-left": {
    label: { "zh-CN": "向左旋转", "en-US": "Rotate Left" },
    description: { "zh-CN": "将图像向左旋转 90°", "en-US": "Rotate the image 90° to the left" },
  },
  "tool:rotate-right": {
    label: { "zh-CN": "向右旋转", "en-US": "Rotate Right" },
    description: { "zh-CN": "将图像向右旋转 90°", "en-US": "Rotate the image 90° to the right" },
  },
  "tool:decrease-tool": {
    label: { "zh-CN": "减小工具大小", "en-US": "Decrease Tool Size" },
    description: { "zh-CN": "减小工具大小", "en-US": "Decrease tool size" },
  },
  "tool:increase-tool": {
    label: { "zh-CN": "增大工具大小", "en-US": "Increase Tool Size" },
    description: { "zh-CN": "增大工具大小", "en-US": "Increase tool size" },
  },
  "phrases:next-phrase": {
    label: { "zh-CN": "下一个短语", "en-US": "Next Phrase" },
    description: { "zh-CN": "在段落视图中跳转到下一个短语", "en-US": "Navigate to the next phrase in paragraph view" },
  },
  "phrases:previous-phrase": {
    label: { "zh-CN": "上一个短语", "en-US": "Previous Phrase" },
    description: {
      "zh-CN": "在段落视图中跳转到上一个短语",
      "en-US": "Navigate to the previous phrase in paragraph view",
    },
  },
  "phrases:select_all_annotate": {
    label: { "zh-CN": "全选并标注", "en-US": "Select All and Annotate" },
    description: {
      "zh-CN": "选择当前短语中的全部文本并创建标注",
      "en-US": "Select all text in current phrase and create annotation",
    },
  },
  "phrases:next-region": {
    label: { "zh-CN": "短语中的下一个区域", "en-US": "Next Region in Phrase" },
    description: {
      "zh-CN": "跳转到当前短语中的下一个区域",
      "en-US": "Navigate to the next region within current phrase",
    },
  },
  "phrases:previous-region": {
    label: { "zh-CN": "短语中的上一个区域", "en-US": "Previous Region in Phrase" },
    description: {
      "zh-CN": "跳转到当前短语中的上一个区域",
      "en-US": "Navigate to the previous region within current phrase",
    },
  },
};

const uiTranslations: Record<string, BilingualText> = {
  click_to_edit: { "zh-CN": "点击编辑快捷键", "en-US": "Click to edit hotkey" },
  cancel_edit: { "zh-CN": "取消", "en-US": "Cancel" },
  disable: { "zh-CN": "停用", "en-US": "Disable" },
  enable: { "zh-CN": "启用", "en-US": "Enable" },
  duplicate_title: { "zh-CN": "快捷键重复", "en-US": "Duplicate hotkey" },
  duplicate_allow: { "zh-CN": "允许重复", "en-US": "Allow Duplicate" },
  duplicate_body: {
    "zh-CN": "快捷键组合“{key}”已被以下操作使用：",
    "en-US": 'The hotkey combination "{key}" is already being used by:',
  },
  duplicate_warning: {
    "zh-CN": "快捷键重复可能导致冲突和意外行为。确定要继续吗？",
    "en-US": "Having duplicate hotkeys may cause conflicts and unexpected behavior. Are you sure you want to proceed?",
  },
  invalid_hotkey: { "zh-CN": "快捷键对象无效", "en-US": "Invalid hotkey object" },
  missing_fields: { "zh-CN": "缺少必填字段：{fields}", "en-US": "Missing required fields: {fields}" },
  enter_json: { "zh-CN": "请输入要导入的 JSON 数据", "en-US": "Please enter JSON data to import" },
  invalid_hotkeys_array: {
    "zh-CN": "格式无效：hotkeys 属性必须是数组",
    "en-US": "Invalid format: hotkeys property must be an array",
  },
  invalid_import_format: {
    "zh-CN": "格式无效：需要快捷键数组或包含 hotkeys 属性的对象",
    "en-US": "Invalid format: expected an array of hotkeys or an object with a hotkeys property",
  },
  no_hotkeys: { "zh-CN": "导入数据中没有快捷键", "en-US": "No hotkeys found in the imported data" },
  hotkey_at_index: { "zh-CN": "索引 {index} 处的快捷键：{message}", "en-US": "Hotkey at index {index}: {message}" },
  unknown_validation: { "zh-CN": "未知验证错误", "en-US": "Unknown validation error" },
  reset_account: {
    "zh-CN": "已恢复并保存所有快捷键的默认设置",
    "en-US": "All hotkeys and settings have been reset to defaults and saved",
  },
  reset_project: {
    "zh-CN": "已重置并保存当前项目的快捷键",
    "en-US": "This project's hotkey override has been reset and saved",
  },
  saved_account: { "zh-CN": "已保存账号的{section}默认快捷键", "en-US": "{section} account defaults saved" },
  saved_project: { "zh-CN": "已保存当前项目的{section}快捷键", "en-US": "{section} project override saved" },
  load_cached: {
    "zh-CN": "无法从服务器加载快捷键，已使用缓存设置",
    "en-US": "Could not load custom hotkeys from server, using cached settings",
  },
  save_failed: { "zh-CN": "无法保存快捷键", "en-US": "Failed to save hotkeys" },
  save_error: { "zh-CN": "保存失败：{error}", "en-US": "Failed to save: {error}" },
  reset_failed: { "zh-CN": "无法重置快捷键", "en-US": "Failed to reset hotkeys" },
  reset_error: { "zh-CN": "重置快捷键失败：{error}", "en-US": "Error resetting hotkeys: {error}" },
  invalid_reset: { "zh-CN": "重置请求无效", "en-US": "Invalid reset request" },
  invalid_config: { "zh-CN": "快捷键配置无效", "en-US": "Invalid hotkeys configuration" },
  auth_required: { "zh-CN": "请先登录", "en-US": "Authentication required" },
  server_error: { "zh-CN": "服务器出错，请稍后重试", "en-US": "Server error - please try again later" },
  network_error: { "zh-CN": "网络出错，请检查网络连接", "en-US": "Network error - please check your connection" },
  imported: { "zh-CN": "快捷键已导入", "en-US": "Hotkeys imported successfully" },
  exported: { "zh-CN": "快捷键已导出", "en-US": "Hotkeys exported successfully" },
  import_error: { "zh-CN": "导入快捷键失败：{error}", "en-US": "Error importing hotkeys: {error}" },
  unknown_error: { "zh-CN": "发生未知错误", "en-US": "Unknown error occurred" },
  invalid_json: { "zh-CN": "JSON 格式无效，请检查后重试", "en-US": "Invalid JSON. Check the format and try again." },
};

const textFor = (text: BilingualText, locale: Locale): string => text[locale];

export const localizeHotkeyUi = (key: string, locale: Locale = getLocale(), vars?: Record<string, string>): string => {
  const text = uiTranslations[key];
  if (!text) return key;
  return textFor(text, locale).replace(/\{(\w+)\}/g, (_, name: string) => vars?.[name] ?? `{${name}}`);
};

export const localizeSection = <T extends Section>(section: T, locale: Locale = getLocale()): T => {
  const title = sectionTranslations[section.id];
  const description = sectionDescriptions[section.id];
  return {
    ...section,
    ...(title && { title: textFor(title, locale) }),
    ...(description && { description: textFor(description, locale) }),
  };
};

export const localizeHotkey = <T extends Pick<Hotkey, "element" | "label"> & Partial<Pick<Hotkey, "description">>>(
  hotkey: T,
  locale: Locale = getLocale(),
): T => {
  const translation = actionTranslations[hotkey.element];
  if (!translation) return hotkey;
  return {
    ...hotkey,
    label: textFor(translation.label, locale),
    ...(hotkey.description !== undefined &&
      (hotkey.description === translation.description["en-US"] ||
        hotkey.description === translation.description["zh-CN"]) && {
        description: textFor(translation.description, locale),
      }),
  };
};

export const useHotkeyTranslations = () => {
  const locale = useSyncExternalStore(subscribeLocale, getLocale, getLocale);
  const translateSection = useCallback(<T extends Section>(section: T) => localizeSection(section, locale), [locale]);
  const translateHotkey = useCallback(
    <T extends Pick<Hotkey, "element" | "label"> & Partial<Pick<Hotkey, "description">>>(hotkey: T) =>
      localizeHotkey(hotkey, locale),
    [locale],
  );
  const translateUi = useCallback(
    (key: string, vars?: Record<string, string>) => localizeHotkeyUi(key, locale, vars),
    [locale],
  );
  return { locale, translateSection, translateHotkey, translateUi };
};
