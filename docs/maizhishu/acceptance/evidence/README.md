# MZS 前端最终验收记录

日期：2026-12-21
环境：`http://127.0.0.1:8082`，已认证用户 `dev@mzs.local`

> **阅读提示（2026-12-22）：** 下文是 2026-12-21 当时的记录，其中三处已被后续改动取代：① 「直接输入 `/system/users` 等地址会触发 Django 404」已由 `ba09db9e2` 修复，2026-12-22 实测直接访问返回 200 且页面正常；② 项目设置从弹窗改为独立页面 `/projects/{id}/settings`；③ 演示数据导入后项目变为 4 个、任务 49 条，不再是「1 个项目」「3 条任务」。各证据目录的适用范围见 [证据目录索引](#证据目录索引2026-12-22-更新)。

## 证据目录索引（2026-12-22 更新）

| 目录 / 文件 | 产生时间 | 环境 | 内容 | 使用注意 |
|---|---|---|---|---|
| `all-routes/` | 2026-12-21 | 8082 | 16 张已认证页面截图 | 部分描述已过时，见上方阅读提示 |
| `all-routes-v2/` | 2026-12-22 01:40 | 8082（当时的数据） | 逐页截图、全站交互回归 29 / 29 | 说明见该目录的 README。截图对应 1 个项目、3 条任务时的数据；29 / 29 只代表脚本覆盖的范围 |
| `branding/` | 2026-12-22 | 8092 隔离实例 | 登录 / 注册 / 找回密码、404、403 / 500 模板渲染、网站图标校验 | 403、500 是模板渲染截图，不是真实响应；8082 上的匿名页复核结果见 [本地抽查记录](../records/2026-12-22-local-spot-check.md) |
| `sidebar-settings/` | 2026-12-22 | 8082 | 侧栏层级、项目设置中文页截图 | |
| `sidebar-alignment/` | 2026-12-22 | 其他构建（空库） | 侧栏展开 / 收起态对齐截图 | 在 8082 的旧构建上复跑未通过，重新构建后通过，详见该目录的 README |
| `demo-seed-8082.json` | 2026-12-22 | 8082 | 演示数据的统计对账、交付下载与页面状态码记录 | 2026-12-22 11:38 复核，数值与当时页面一致 |

## 真实已认证浏览器证据

以下 01–16 截图均由已认证的 `cindy_browser` user-browser 在 8082 实际 SPA 页面中查看后，从 Cindy 内容寻址媒体目录复制到本目录；没有使用未认证离屏渲染截图。

```text
all-routes/01-home.png
all-routes/02-projects.png
all-routes/03-create-project.png
all-routes/04-models.png
all-routes/05-project-settings.png
all-routes/06-prelabel-settings.png
all-routes/07-prelabel-trigger.png
all-routes/08-delivery-center.png
all-routes/09-task-center.png
all-routes/10-system-users.png
all-routes/11-system-roles.png
all-routes/12-role-permissions.png
all-routes/13-system-menus.png
all-routes/14-datamanager.png
all-routes/15-annotation-editor.png
all-routes/16-account-theme-language.png
```

系统页是通过首页侧栏 SPA 点击进入的；直接输入 `/system/users`、`/system/roles`、`/system/menus` 在当前干净后端仍会触发 Django 404，这是服务端未提供 SPA fallback 的环境行为。

## 逐页结果

| 编号 | 页面 / 路由 | 结果 | 真实核对内容 |
|---|---|---|---|
| 01 | 首页 `/` | 通过 | 中文侧栏、统计卡片、最近项目、近 14 天任务图表 |
| 02 | 项目列表 `/projects` | 通过 | 1 个项目、搜索/状态筛选、表格、分页、进入/设置/删除 |
| 03 | 新建项目 `/projects/create` | 通过 | 基本信息、智能预标注配置、模型选择、触发时机、阈值、下一步 |
| 04 | 模型仓库 `/models` | 通过 | 新建模型、搜索、适配器/状态筛选、空态、分页 |
| 05 | 项目设置 | 通过 | 常规设置弹窗、项目名称/描述、颜色、任务采样、保存 |
| 06 | 预标注设置 | 通过 | 项目设置“智能标注”标签页：智能预标注开关、模型入口、触发选项、预测显示阈值和高置信度自动采纳 |
| 07 | 预标注触发 | 通过 | 数据管理点击“智能标注”后打开“开始智能预标注”弹窗，包含当前模型、任务范围、阈值、覆盖预测和“立即开始” |
| 08 | 交付中心 `/deliveries` | 通过 | 新建交付任务、搜索、项目/格式/状态筛选、空态、分页 |
| 09 | 任务中心 | 通过 | 清理已完成任务、刷新、全部/进行中/已暂停/已完成/失败及类型筛选 |
| 10 | 系统用户 `/system/users` | 通过 | `dev@mzs.local` 1 项、搜索、状态/角色筛选、状态开关、分页和操作 |
| 11 | 系统角色 `/system/roles` | 通过 | 管理员、任务管理员、数据标注员 3 个内置角色 |
| 12 | 角色权限抽屉 | 通过 | 角色页“分配权限”打开右侧权限树，取消/保存按钮完整 |
| 13 | 系统菜单 `/system/menus` | 通过 | 菜单管理实际页面显示 8 项菜单、路由/权限/排序/状态列及新增子项/编辑/删除操作 |
| 14 | 数据管理 `/projects/1/data` | 通过 | 3 条任务、筛选/标注/智能标注/工具栏/导入导出/视图控件；底部统计已为中文“任务 / 已提交标注 / 预测” |
| 15 | 标注编辑器 `/projects/1/data?tab=2&task=1` | 通过 | 任务 1、返回/上一条/下一条、标注区域、信息/评论/历史面板、提交按钮 |
| 16 | 账号/主题/语言 | 通过 | 账号菜单、主题、语言、快捷键说明、退出登录入口 |

## 其余路由

已纳入共享视觉样式范围：登录、注册、密码找回、账号各 section、项目导入、Webhook、存储、预标注、错误页/ErrorBoundary、DataManager、标注编辑器。登录/注册在已登录会话会重定向首页；密码找回和部分错误页没有在当前已认证环境形成可重复的 canonical SPA URL，因此没有伪造截图或把它们标记为真实通过。

## 代码验证

- 系统页、DataManager、i18n 测试：15 passed / 0 failed
- DM i18n + MzsDmBar 测试：7 passed / 0 failed
- `bun run build:dev`：通过
- Biome：通过；仅有既存 DataManager inline-style token warnings
- `git diff --check`：通过
- UI commit：`d5eee1318 feat(ui): unify MZS frontend shell and routes`
- DM 文案修复：`7c5daa193 fix(dm): translate task summary labels`
- 验收记录前序提交：`95e6fc014`、`2ac4f7d42`
