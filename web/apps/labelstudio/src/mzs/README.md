# mzs：迈智数定开前端（F1 全局壳 / 首页 / 系统页）

契约来源：`docs/maizhishu/contracts/`（`openapi.yaml` v0.1.0、`jobs-and-errors.md`、`permissions.yaml`）。
本目录只放定开域代码，不改标注引擎；类型集中在 `types.ts`，与 OpenAPI 的 schema 一一对应。

## 目录

| 路径 | 作用 |
|---|---|
| `types.ts` | 契约类型（整数 ID/版本、错误码、分页、菜单、概览、系统管理） |
| `access/catalog.ts` | 权限码白名单与展示树、route_key 白名单、默认菜单树、内置角色默认权限 |
| `api/client.ts` | `/api/mzs/v1` 客户端：同源 Session + CSRF、错误 envelope、带引号的 `If-Match`、`Idempotency-Key` |
| `api/index.ts` | 真实后端与浏览器内 mock 的分发（`auto` / `mock` / `real`） |
| `api/mock/` | 浏览器内 mock 服务与 fixture，按契约实现状态码与校验 |
| `api/hooks.ts` | react-query hooks（access / preferences / overview / users / roles / menus） |
| `i18n/` | 中英字典与 locale store（cookie + localStorage 快照，账户偏好加载后对齐） |
| `theme/` | 主题偏好（light / dark / system）与品牌 token（主色换蓝） |
| `shell/` | 左侧导航、顶栏、账号菜单、加载过渡、mock 场景面板 |
| `pages/Home/` | 首页概览看板 |
| `pages/System/` | 用户 / 角色 / 权限分配 / 菜单管理 |
| `pages/Projects/` | 项目列表、两步新建项目、项目设置弹窗（常规 / 标注配置 / 标注界面 / 智能标注 / 危险操作） |

## 接口来源与验收场景

- 默认 `auto`：先探测一次 `GET /me/access`，后端不存在（404/501/网络不可达）时整会话回落 mock。
- 强制：`?mzs_api=mock` 或 `?mzs_api=real`（也可用 `localStorage["mzs.api.mode"]`）。
- 场景（仅 mock）：侧边栏底部面板，或 `?mzs_scenario=` / `localStorage["mzs.mock.scenario"]`
  `default | empty | no_storage | error | forbidden | noaccess | annotator`。

## 本地验证

```sh
cd web
bun install --frozen-lockfile
bunx biome check apps/labelstudio/src/mzs                 # 静态检查
bun test apps/labelstudio/src/mzs                         # 单测（mock 契约、i18n、菜单、壳与页面冒烟）
bun run build:dev                                         # 前端构建
```

## F2 现状

- 已完成（mock 可走）：项目列表（搜索 / 状态 / 进度 / 创建人 / 分页 / 进入项目 / 设置 / 删除）、两步新建（基本信息 + M1 关闭态预标注 → 模板与配置预览 → 提交，异常不丢输入、未保存拦截）、项目设置弹窗五个标签页、危险清理「预览 → 输入项目名确认 → 维护 Job」全链路。
- 契约扩展（仅前端 mock）：`PATCH /projects/{id}`、`DELETE /projects/{id}` 用于在无原生后端时保存常规/标注配置/标注界面与删除项目；真实模式仍走原生项目接口。
- 数据管理（应用层追加，不改 DM/编辑器装载链路）：`pages/DataManager/MzsDmBar.tsx` 提供状态快捷筛选（全部 / 未标注 / 已标注，口径为 completed_at 为空，与后端 is_labeled 一致）、开始标注（复用 DM `startLabelStream`）与智能标注入口；进入标注态后工具条自动隐藏。`PrelabelTriggerModal.tsx` 为截图 07 的预标注触发弹窗（四种范围 + 覆盖开关，M1 默认关闭，mock 场景 `prelabel_enabled` 可走受理路径）。
- 未做：行内「标注 / 源数据 / 删除」操作列、专注态与任务切换保护、DM 原生工具条文案中文化。前两项要改 `libs/datamanager` 表格与 `lsf-sdk`，需与实机走查一起做。

## 已知边界

- mock fixture 是演示数据（对齐截图形态），与 `contracts/fixtures.yaml` 的 QA 固定样本不同；
  QA 对账请用 `contracts/mock.py` 的响应，通过请求拦截或 `?mzs_api=real` 接入。
- 顶栏铃铛是任务中心占位（F3 接管）；`deliveries` 路由未接通，侧边栏渲染为禁用项。
- mock 模式下的项目 id 与真实环境不一致时，mock 会按需补一个占位项目（计数为 0），保证设置与预标注路径可走；真实数据以原生接口为准。
- 内置菜单带 `system: true`（三金拍板的契约补充）；缺失时按非内置处理，服务端仍以 409 SYSTEM_MENU_PROTECTED 兜底。
- 首次访问默认语言 zh-CN；账户偏好加载后对齐。
- 既有页面（项目、DM、编辑器）的文案仍是英文，属 F2/F3 范围。
