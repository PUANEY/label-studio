# 原生界面中英双语接入方案（空空儿调研，2026-12-21）

结论：不要另起一套 i18n，不要开启 Django 全站 `USE_I18N`。最小侵入方案 = 复用定开 locale/cookie + 把运行时下沉到 `@humansignal/core` + Django 小型翻译标签 + 原生组件逐点接字典。编辑器已有 `params.messages` 注入点可复用，但只覆盖少量消息；动态切换必须订阅更新现有消息环境与组件，不能重建 LabelStudio。

## 现状与证据

- 定开壳已有机制：`web/apps/labelstudio/src/mzs/i18n/index.ts:14-75`（`mzs_locale` cookie + `mzs.locale` localStorage，首次默认 zh-CN，同步 `<html lang>`）；`main.tsx:4-9` 与 `mzs/theme/bootstrap.ts` 已在 render 前初始化；账户偏好由 `MzsShell.tsx:18-29` 对齐。`dictionary.ts` 约 366 键，只覆盖定开新页面。
- 原生前端没有统一 i18n 框架：`web/package.json` 无 i18next/react-intl；DM 约 50 个文件、editor 超过 100 个文件有英文硬编码，属于大范围改造，不能一次性全局替换。
- DM 热点：`components/DataManager/{DataManager.jsx,Toolbar/*}`、`Filters/*`、`Common/{Tabs,Table,FieldsButton,Pagination}`、`MainView/DataView/empty-state`。
- 编辑器热点：`BottomBar/*`、`SidePanels/*`、`Settings/*`、`TopBar/*`、`Comments/*`、`Timeline/*`、`tools/*`、`utils/messages.jsx`。
- Django：`USE_I18N=False`、`LANGUAGE_CODE='en-us'`，不要为定开改成 True；`templates/base.html:7`、`simple.html:6` 固定 `lang="en"`；登录模板有旧版 `users/templates/users/user_{base,login,signup}.html` 和新版 `users/new-ui/` 两套，都要改；`users/views.py:95-118,153-156` 按 feature flag 选择。
- 编辑器注入点：`editor/src/env/production.js:58-60` 合并 `params.messages` 与 `utils/messages.jsx`；DM 的 `sdk/lsf-sdk.js` 传 `options.messages`；但大量文案不经过 `getEnv().messages`，仅注入不够动态切换。

## 推荐方案

### A. 单一 locale 与字典来源
- 把定开 locale runtime 下沉到 `web/libs/core/src/lib/i18n/`（保留 `getLocale/useI18n/t/subscribeLocale/translateErrorCode` 和 cookie/localStorage 规则）；`mzs/i18n/index.ts` 只做兼容导出与定开格式化函数。
- 原生 DM、editor、app-common 都从 `@humansignal/core` 用同一 store，避免反向 import 定开 app。
- `docs/maizhishu/i18n/ui-strings.zh-en.json` 作为唯一文案源（芝浦产出）；校验键全集一致、占位符一致、无重复 key、英文不得缺失、禁止把业务数据写进字典。

### B. Django 登录与模板
- `core/context_processors.py` 增加定开上下文：只接受 `mzs_locale=zh-CN|en-US`，缺失/非法默认 `zh-CN`；`core/templatetags/mzs_i18n.py` 增加 `mzs_t` 和变量插值。
- `templates/base.html`、`simple.html` 用该值输出 `<html lang>`；`base.html` 的 `APP_SETTINGS` 增加当前 locale 供首屏对齐。不要启用全站 Django i18n。
- 旧版与 `new-ui` 的 base/login/signup 静态文本改走 `mzs_t`；`user_tips.html` 用字典固定提示或定开环境隐藏远程 Heidi tips。
- 表单/认证错误用稳定 code 再翻译，不做英文句子匹配。`users/forms.py:17,44-62` 把“密码错误”和“账号停用”都合并成 `INVALID_USER_ERROR`，若保留 AC-01-01“账号已停用”口径需拆错误类型。

### C. 原生 DM 与编辑器（不重建实例）
- `initializeDataManager.js` 在现有 `labelStudio` 配置注入当前语言 editor messages；`lsf-sdk.js` 与 `env/production.js` 沿用现有转发，不改任务加载链路。
- 编辑器外层/App 订阅 `subscribeLocale`：语言变化时原地更新 `getEnv(store).messages` 的可翻译项；被改造的 React 组件用共享 `useI18n` 触发重渲染。**不得改组件 key、destroy store、重新 new LabelStudio、重新 Hotkey.setKeymap**，保留当前任务、未提交区域、撤销栈和快捷键。
- `utils/messages.jsx` 参数化函数改读共享字典；媒体 URL、标签名、异常详情按原变量传入并转义。
- DM/编辑器 JSX、tooltip、aria-label 按热点逐个替换；Konva/Canvas/MobX 非 React 文案在生成处调用 `t()`，不扫描 DOM 后置替换。

### D. 系统提示与 API 错误
- `providers/ApiProvider.tsx:40-51,87-98,118-143`、`app/ErrorBoundary.jsx`、`components/DraftGuard/DraftGuard.jsx:17-25`、DM `sdk/*operation-toast*` 统一走 `translateErrorCode`。
- MZS `error.code` 直接映射；原生旧接口没有稳定 code 的，先在后端错误边界补 code 或明确 endpoint+status 映射，禁止正则翻译任意服务端 message。技术详情、request_id、URL 保持原值。

## 字典与代码分工

可由芝浦 JSON 提供：登录/注册静态标题字段按钮提示；DM 工具栏/筛选/分页/空态/列选择/确认/统计模板；编辑器 Submit/Update/Skip/Accept/Reject、侧栏标题空态、工具按钮、设置项、快捷键说明、常见错误；稳定错误码文案与 `{name}` 占位模板。

必须代码处理：React/MobX 状态订阅、字典读取、参数插值；复数、日期、数字、快捷键组合；`core/lib/topbar/review-accepted-state.ts` 这类返回文案的函数应返回 key 或调用时取 `t()`；Django form errors、旧 API 错误码、远程 Heidi tips、Canvas/Konva 即时提示；快捷键展示只翻译 `Hotkeys/defaults.js`、`core/settings/keymap.json`、`editorsettings.js` 的 label/description 显示层，**不得改** `section/element/action id/key/combo/tagName/type/route`；用户数据不翻译（项目名、任务内容、XML `<Label value>`、模型输出、预测标签、自定义按钮指令）。

## 给妹妹的文件清单

1. 基础：`web/libs/core/src/lib/i18n/*`、`apps/labelstudio/src/mzs/i18n/*`、`main.tsx`（保持初始化顺序）。
2. Django：`core/context_processors.py`、`core/templatetags/mzs_i18n.py`、`templates/{base,simple}.html`、旧版与 `new-ui` 登录模板、`users/forms.py`（仅认证错误类型）。
3. DM 接入：`pages/DataManager/{initializeDataManager.js,DataManager.jsx}`；`libs/datamanager/components/{DataManager,Filters,Common,MainView}`；错误展示才触 `sdk/{dm-sdk,lsf-sdk}`，不动加载/保存逻辑。
4. 编辑器接入：`editor/src/{LabelStudio.tsx,utils/messages.jsx,components/App/App.jsx}`；随后 `BottomBar`、`SidePanels`、`Settings`、`TopBar`、`Comments`、`Timeline`、`tools`。
5. 共享文案：`core/lib/topbar/review-accepted-state.ts`；`app-common/.../Hotkeys/{defaults.js,Help.tsx,Section.tsx,Item.tsx}`；`editor/core/settings/{editorsettings.js,keymap.json}` 仅显示层。
6. 系统错误：`providers/ApiProvider.tsx`、`app/ErrorBoundary.jsx`、`DraftGuard.jsx`、DM operation toast 模块。

## 风险与验收

- 最大风险是编辑器重绘/状态丢失：断言切换语言前后为同一 store，未提交区域与撤销栈仍在，快捷键提交/下一条/撤销行为不变，AI 结果回来不刷新编辑器。
- 登录覆盖 feature flag 两套模板；首次无 cookie 默认中文，清 cookie/跨浏览器后由账户偏好对齐。
- 按 AC-01-02 做浅深×中英四组合：登录、首页、项目列表、DM、编辑器、项目设置、任务中心；再覆盖图像、文本、音频、视频、时序。
- 将“目标页面英文残留扫描 + 字典 key/占位符校验”加入 CI。
