# 原始截图场景对应表

编号使用原始文件名前缀。截图中的数量、时延、体量及文案是示例。接口列中的 operationId 对应 [OpenAPI](openapi.yaml)，原生入口见 [迁移矩阵](access-matrix.md)。

| 场景 | 原文件 | 考核点 | UI/QA 路径 | 接口或样例 |
|---|---|---|---|---|
| 01 | `01-home.png` | 1、2 | 四卡、最近项目、14 日含零趋势、空分母及未知空间 | `getOverview`、`listProjects` |
| 02 | `02-projects.png` | 3 | 搜索、状态、创建人、进度、分页和新建入口 | `listProjects`、`getProject` |
| 03 | `03-create-project.png` | 3、6 | 基本信息和策略 → 模板预览 → 最终提交，M1 开启拒绝 | `createProject`、`checkCompatibility`、原生 XML validate |
| 04 | `04-models.png` | 5 | 搜索、健康检查、实际运行时、绑定、编辑删除、敏感字段隐藏 | `listModels`、`getModel`、`startModelCheck`、`getModelCheck`、`checkCompatibility`、`updateModelBinding` |
| 05 | `05-project-settings.png` | 3 | 设置五页、深链、危险预览与确认，原生整项目清空迁移 | `getProject`、`previewPurge`、`submitPurge`、`getJob`、原生设置 |
| 06 | `06-prelabel-settings.png` | 6 | 启停、三种触发、阈值、自动采纳权限 | `getPrelabelPolicy`、`updatePrelabelPolicy`、`getModelBinding` |
| 07 | `07-prelabel-trigger.png` | 6 | 四种范围、只覆盖预测、选中校验、受理与结果 | `previewPrelabels`、`createPrelabels`、`getJob` |
| 08 | `08-delivery-center.png` | 8 | 跨项目筛选、单项目创建、文件与清单双入口、过期新建 | `listDeliveryFormats`、`listDeliveries`、`createDelivery`、`getDelivery`、`downloadDelivery`、`deleteDelivery`、`actOnJob` |
| 09 | `09-task-center.png` | 9 | 铃铛、活动、状态多值筛选、动作、结果跳转、仅隐藏 | `listJobs`、`getJob`、`actOnJob`、`dismissTerminalJobs` |
| 10 | `10-system-users.png` | 10 | 检索成员、启停、分角色、撤销成员、末位管理员保护 | `listMembers`、`createMember`、`updateMember`、`revokeMember` |
| 11 | `11-system-roles.png` | 10 | 检索角色、启停及系统角色保护 | `listRoles`、`createRole`、`updateRole`、`deleteRole` |
| 12 | `12-role-permissions.png` | 10 | 用稳定权限码授权、无角色无业务菜单、撤权刷新 | `getRole`、`replaceRolePermissions`、`getAccess` |
| 13 | `13-system-menus.png` | 10 | 目录/页面/按钮、静态键、父子关系和权限过滤 | `listMenus`、`createMenu`、`updateMenu`、`deleteMenu`、`getAccess` |
| 14 | `14-datamanager.png` | 4、6 | 开始/行内进入、批量操作、快速筛选、返回保留位置 | `startWorkbench`、`previewPrelabels`、原生 DM/views/task APIs |
| 15 | `15-annotation-editor.png` | 4、6 | 专注态、上一/下一条、保存后切换、单删、AI 后只刷新预测栏 | `createTaskPrelabel`、`getJob`、原生 next/草稿/标注/删除 |
| 16 | `16-account-theme-language.png` | 1 | 深浅与中英组合、快捷键、退出及清缓存 | `getAccess`、`getPreferences`、`updatePreferences`、原生快捷键/退出 |

考核点 7（独立推理）和 11（运维）为服务类验收，原始包未分配截图。
