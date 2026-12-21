# 原生界面中英双语文案表

> **用途：** 为「中英双语全局覆盖」准备文案资产。本目录只登记 Label Studio **原生界面**中需要中文化的英文文案；定开新增的壳与页面（导航、首页、项目列表、系统管理等）的字典在 `web/apps/labelstudio/src/mzs/i18n/dictionary.ts`，不在此重复。接入方案见 [i18n-plan.md](./i18n-plan.md)（前端工作包维护），该方案把本文件列为唯一文案源。
> **状态：** 文案资产，未接入前端。条目均取自当前源码（`develop` 分支），`source` 字段指向文件与行号；实现全局翻译时以源码为准，行号变化不影响 key。
> **术语：** 与 [用户手册术语表](../user-guide/glossary.md) 和客户截图 01–16 一致：项目、任务、标注、预测、预标注、区域、关系、草稿、交付中心、模型仓库等。已有 `mzs` 字典的词条（如「开始标注」「智能标注」「全部 / 未标注 / 已标注」）沿用同一译法。

## 文件

| 文件 | 内容 |
|---|---|
| [ui-strings.zh-en.json](./ui-strings.zh-en.json) | 机器可读文案表，结构 `{module: {key: {en, zh, source}}}` |

```json
{
  "dm.toolbar": {
    "order_by": { "en": "Order by", "zh": "排序", "source": "web/libs/datamanager/src/components/DataManager/Toolbar/OrderButton.jsx:31" }
  }
}
```

- `en`：源码中的英文原文；由模板拼接的文案用 `{count}` 等占位符表示运行时插入的值。
- `zh`：建议的中文译文。
- `source`：`路径:行号`；同一文案在多处出现时用 `; ` 分隔。

## 覆盖范围（291 条，15 个模块）

| 模块 | 条数 | 内容 | 主要来源 |
|---|---|---|---|
| `login` | 16 | 登录页与注册页：邮箱、密码、保持登录、登录/注册按钮、账号不匹配提示；新旧两套登录模板都已标注 | `label_studio/users/templates/users/new-ui/user_login.html`、`user_signup.html`、旧版 `user_login.html`、`label_studio/users/forms.py` |
| `error_pages` | 10 | 403 / 404 / 500 错误页的标题、提示与按钮 | `label_studio/templates/{403,404,500}.html` |
| `system_messages` | 16 | 通用提示（错误 / 警告 / 成功 / 提示）、数据管理页错误提示、媒体无法播放、标注人数达上限、复制 / 删除标注的确认与失败提示 | `web/libs/editor/src/components/Infomodal`、`AnnotationsCarousel`、`stores/AppStore.js`、`web/libs/datamanager/src/components/App` |
| `dm.toolbar` | 30 | 数据管理工具栏：操作、标注任务、列、排序、刷新、视图、导入、导出、行密度、重置与默认视图、任务计数 | `web/libs/datamanager/src/components/DataManager/Toolbar` |
| `dm.tabs` | 7 | 视图标签页：新建、重命名、创建副本、保存、关闭 | `web/libs/datamanager/src/components/Common/Tabs` |
| `dm.filters` | 35 | 筛选：添加 / 移除条件、且 / 或、列、条件、全部比较运算符（包含、等于、介于、早于……）、最小 / 最大值、固定到侧栏、JSON 复制粘贴 | `web/libs/datamanager/src/components/Filters` |
| `dm.tasks` | 38 | 任务列表：行右键菜单（对比全部标注、复制任务 ID、查看源数据）、源数据查看器、列选择器、空状态文案、网格视图预览与快捷键提示 | `Common/Table`、`Common/TaskSourceViewer`、`MainView/DataView/empty-state`、`MainView/GridView` |
| `dm.bulk_actions` | 8 | 批量操作的服务端标题：获取预测、删除任务 / 标注 / 预测、从预测创建标注、生成下一条任务、移除重复任务、缓存标签 | `label_studio/data_manager/actions/*.py` |
| `editor.bottombar` | 31 | 标注编辑器底部工具栏：提交 / 更新及其快捷键提示、接受 / 修正并接受 / 拒绝 / 跳过 / 取消跳过、撤销 / 重做 / 重置、标注说明、设置、自动标注、自动采纳建议、未完成区域提示 | `web/libs/editor/src/components/BottomBar`、`TopBar`、`AnnotationTab`、`web/libs/core/src/lib/topbar/review-accepted-state.ts` |
| `editor.sidepanels` | 51 | 侧边面板：区域 / 历史 / 关系 / 信息 / 评论 / 自定义标签页，区域大纲与空状态、分组方式、区域详情、创建关系、删除区域 / 关系、评论操作、起止帧 | `web/libs/editor/src/components/SidePanels`、`Comments`、`CurrentEntity` |
| `editor.tools` | 16 | 图片工具：放大 / 缩小 / 适应窗口 / 实际大小 / 平移 / 旋转 / 亮度 / 对比度、画笔 / 橡皮擦 / 魔棒 / 移动 / 位图遮罩、自动检测 | `web/libs/editor/src/tools`、`components/Toolbar` |
| `editor.settings` | 8 | 标注界面设置弹窗：常规、快捷键表头、纵向显示标注 | `web/libs/editor/src/components/Settings` |
| `editor.task_summary` | 15 | 信息面板：任务摘要、任务数据、一致性、标注 / 预测数量、标注员、分布、标准答案 | `web/libs/editor/src/components/TaskSummary` |
| `editor.history` | 7 | 标注历史状态：已接受 / 已拒绝 / 已修正 / 已更新 / 已跳过 / 草稿、未保存修改 | `web/libs/editor/src/components/CurrentEntity/AnnotationHistory.tsx` |
| `editor.entities` | 3 | 对象名称：标注、任务、关系 | `web/libs/editor/src/mixins/AnnotationMixin.js`、`stores/TaskStore.js`、`stores/RelationStore.js` |

## 译法约定

1. **与截图一致**：截图 14、15 中已出现的译法优先——「源数据」（View Task Source）、「区域」（Regions）、「关系」（Relations）、「信息」（Info）、「历史」（History）、「对比全部」（Compare All）、「提交」（Submit）、「标签」（Labels）。
2. **与术语表一致**：Task → 任务，Annotation → 标注，Prediction → 预测，Region → 区域，Relation → 关系，Draft → 草稿，Agreement → 一致性，Ground Truth → 标准答案，Auto-Accept → 自动采纳。
3. **只翻译产品界面**：不改写用户数据、标签名称、项目名称、模型输出（与 W0 冻结口径一致）。
4. **占位符**：`{count}` 表示运行时数字，例如 `{count} Tasks` → `{count} 条任务`；快捷键按键名（Ctrl、Enter、Escape）保留英文。
5. **品牌名不翻译**：Label Studio、迈智数。

## 未覆盖项

以下内容尚未登记，实现全局翻译时需要继续补充：

| 范围 | 说明 |
|---|---|
| 标签控件内部文案 | `web/libs/editor/src/tags/**` 中各标注控件（文本框、分类、对话等）的提示与占位符 |
| 高级一致性面板 | `TaskSummary/agreement-dashboard/**` 的批量审核、维度表格等文案（只收录了 3 条） |
| 分类、时间轴、视频控件 | `NewTaxonomy`、`Timeline`、`VideoCanvas`、`TimeSeries`、`Ranker`、`HtxTextBox` 的控件文案 |
| 评论高级操作 | 评论链接 / 取消关联的完整流程文案 |
| 数据管理其余界面 | 列选择器的完整分组、导入 / 导出对话框、云存储表单、标签流（Label Stream）页面；支付状态列（本项目不使用，未收录） |
| 账号与快捷键页面 | `/user/account` 个人设置、快捷键自定义页面、密码重置与邀请邮件模板 |
| 服务端提示 | Django 表单错误、allauth 提示、REST framework 错误 JSON、各 Django 视图中的消息（只收录了登录错误与 8 条批量操作标题） |
| 通用提示条 | `web/libs/ui` 的 toast、确认框等通用组件文案（如「已复制到剪贴板」） |
| 项目设置页 | 原生项目设置各标签页文案（定开版本由项目设置弹窗接管，归 F2 / F3 范围） |

## 维护约定

1. 新增条目先在源码中确认英文原文与位置，再写入 `source`；不要凭记忆填写行号。
2. 同一英文文案在多个模块出现时，各模块分别登记，但 `zh` 必须一致。
3. 源码文案变化时更新对应条目的 `en` 与 `source`；已不再使用的条目可以删除，但不要改动仍被引用的 key。
4. 本文件只登记原生界面；定开壳与页面的文案请更新 `web/apps/labelstudio/src/mzs/i18n/dictionary.ts`。

## 自检结果

按接入方案对文案源的要求逐项核对过：`module.key` 无重复；`en`、`zh`、`source` 均不为空；带占位符的条目中英文占位符一致；每条 `source` 指向的文件都存在，英文原文能在对应行号附近找到（8 条由模板拼接的文案按渲染结果登记，见「译法约定」第 4 条）。
