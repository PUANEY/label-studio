# M0 模块接入指南

## 从模块目录开始

在 `web/apps/labelstudio/src/mzs/pages/<模块>/` 编写页面、模块内组件和测试。页面从 `../../ui` 引用共享组件，从 `../../i18n` 引用 `useI18n()`，从 `../../api/hooks` 获取权限、查询和变更入口。

```tsx
import { Button, type TableColumnsType } from "antd5";
import { PlusOutlined } from "ant-design-icons5";
import { DataTable, FilterBar, PageHeader } from "../../ui";
import layout from "../../ui/layout.module.css";
```

原生标注编辑器和 Data Manager 仍依赖 Ant Design 4.24.16。代码中有 `Dropdown`、`Menu`、`TreeSelect`、`Form` 和 `Table` 等 v4 用法。依赖直接升级会改变弹层 API 和样式加载，需要另行迁移这些调用。M0 通过别名安装 Ant Design 5.29.3、icons 5.6.1 和 dayjs 1.11.20。`MzsAntProvider` 将组件和图标前缀设为 `mzs-ant` 与 `mzs-anticon`。受控弹层继承同一 `ConfigProvider`，由 Ant Design 挂入 `body`，以避免被表格或侧栏裁切。调用通知时在 provider 内使用 `notification.useNotification()` 并渲染其 holder。全局 reset 和静态 `Modal.confirm()`、`message.*` 不适用于这个双版本结构。

## 布局和组件

| 项目 | 标准 |
| --- | --- |
| 亮暗主题 | 跟随账号偏好和操作系统。Ant 亮色主色 `#2f6fe0`，暗色 `#529eee` |
| 页面与卡片 | 页面内边距 24px，卡片正文 20px |
| 文字和圆角 | 基础正文 14px，页面标题 24px，通用圆角 8px |
| 表单控件 | 标准 36px，紧凑 32px，主要认证控件 40px |
| 表格 | `middle` 密度，标准单元格 12px × 16px，紧凑 8px × 12px |
| 间距 | 8px、12px、16px、24px。页面区块间隔 24px |

- `layout.pageStack` 适合新整页，内含 24px 页边距和区块间隔。已有页面容器迁移时避免重复套两层边距。`PageHeader` 提供 `h1`、描述和操作区。`FilterBar` 带可访问的分组名称并支持自动换行。
- `DataTable<Row>` 接收稳定的 `rowKey` 和类型化列，默认关闭分页。服务端列表把 `current`、`pageSize`、`total` 和 `onChange` 传入 `pagination`，筛选后重置页码。`loading` 绑定查询状态，`locale.emptyText` 支持独立空态，错误和重试由页面负责。
- `EmptyState` 支持说明和操作。`StatusTag` 同时传入可读文字与 `neutral`、`processing`、`success`、`warning` 或 `error` 语义色。
- `FormModal<Values>` 使用纵向 `Form.Item`，`onSubmit` 只接收校验后的值。加载中禁用提交、关闭和 Ant 表单输入。页面负责失败时保留字段、成功时关闭，切换编辑对象时按记录重置表单。
- `DangerConfirm` 用于删除等破坏性操作。标题、说明与确认按钮应指出影响的对象，异步操作通过 `loading` 防止重复确认。存在清理预览等业务校验时继续由模块处理。
- `PageDrawer` 用于列表上下文中的详情和长流程，默认右侧打开，点遮罩保留当前页。短表单适合弹窗。两个组件都由调用者管理 `open`、`onClose`，关闭后焦点应回到打开它的操作。

## API、权限、路由

`mzsRequest` 接收相对路径，例如 `/me/access`，实际请求 `/api/mzs/v1/me/access`。通过 `mzs/api/hooks.ts` 与 query keys 共享缓存和错误处理，用 `mzs/i18n` 管理双语文案。需授权的查询等 `usePermissions()` 解析后再启动。菜单由 `/me/access` 的 `menu_tree` 决定。页面和按钮仍按能力分别控制，服务端负责最终鉴权。

页面在自己目录设置现有路由约定所需的 `path`。需要导航入口时，由框架 owner 将页面加入 `src/pages/index.js`，在 `mzs/access/catalog.ts` 与后端 `mzs/access/catalog.py` 对齐现有路由 key、菜单 key 和能力，必要时同步后端路由表与 `mzs/access/route_gate.py`。顶部上下文操作走现有页面 `context` 契约。标注工作台保留原生编辑器挂载点及 `--header-height` 扣减契约。

## 并行开发

- 各模块分支从同一个 M0 提交创建，各自持有 `mzs/pages/<模块>/` 下的文件和对应测试。改共享 API 或翻译表前把新增接口、query key 和翻译 key 通知框架 owner，集中接入，以免多个模块同时修改同一处。
- 框架 owner 持有 `mzs/shell/`、`mzs/ui/`、`mzs/theme/`、全局路由注册、访问菜单 catalog、Vite 入口、依赖锁文件与认证公用模板。模块需要变更时提供页面 import、路由、菜单和权限的最小登记信息。
- 从 `web/` 执行 `bun run test:unit apps/labelstudio/src/mzs/ui/ui.test.tsx` 验证共享组件契约。模块提测时附亮暗截图、权限状态和请求断言，标明本地实际端口。
