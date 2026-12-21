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

## 已知边界

- mock fixture 是演示数据（对齐截图形态），与 `contracts/fixtures.yaml` 的 QA 固定样本不同；
  QA 对账请用 `contracts/mock.py` 的响应，通过请求拦截或 `?mzs_api=real` 接入。
- 顶栏铃铛是任务中心占位（F3 接管）；`deliveries` 路由未接通，侧边栏渲染为禁用项。
- 既有页面（项目、DM、编辑器）的文案仍是英文，属 F2/F3 范围。
