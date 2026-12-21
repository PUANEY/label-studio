# API 与旧动作权限矩阵

[权限代码和四类角色样本](permissions.yaml) 是唯一代码表。定开 API 的逐条 `method + path + operationId + x-permissions` 矩阵在 [OpenAPI](openapi.yaml) 中。代码数组取交集。`member` 是有效组织成员上下文标记，不纳入角色授权。以下条件与每条接口的基础权限累加。

| 定开操作 | 条件门槛 |
|---|---|
| `getAccess`、`getPreferences`、`updatePreferences` | 当前有效成员本人。无角色访问账号偏好时仍不获业务权限。 |
| `getOverview` | 按 `projects.view` 和对象范围统计。无可见项目时使用空数据口径。 |
| `createProject` | 启用预标注须 `models.view` + `models.bind` + `prelabel.manage`。设置自动采纳须 `prelabel.auto_accept`。 |
| `checkCompatibility` | 用已有项目检查时另需 `projects.view` 并验证对象关系。 |
| `listModels`、`getModel` | 仅 `models.manage` 可见端点。凭证引用永不回显。 |
| `startWorkbench` | 只读开始入口允许 `tasks.view`。取得标注锁须 `annotations.create` 且目标任务可见。 |
| `updatePrelabelPolicy` | 修改自动采纳须 `prelabel.auto_accept`。 |
| `createMember`、`updateMember` | 分配角色另需 `system.roles.manage`，保护最后有效管理员。 |
| `listJobs`、`getJob` | `jobs.view` 加对应域视图权限。预标注用 `projects.view`，交付用 `deliveries.view`，维护用 `projects.purge`。 |
| `actOnJob` | 同 Job 读取域门槛。预标注 pause/resume/cancel/retry 须 `prelabel.run`，交付 cancel/retry 须 `deliveries.manage`，维护 cancel/retry 须 `projects.purge`。dismiss 仅本人可见面板。 |
| `dismissTerminalJobs` | 仅隐藏本人可见的终态业务 Job。 |
| 交付下载、项目详情及所有 ID 定位 | 认证组织与真实对象关系、范围、关联项目状态同时满足。跨组织或不可见返回 404。下载逐次检查。 |

## 生产可见范围

生产采用 `org`。当前组织的有效成员拥有 `projects.view` 时，可查看组织内的项目。任务、标注、媒体和交付仍分别检查对应动作权限及真实归属。B1 无需建立 `ProjectGrant` 表。服务端从认证上下文取得组织，列表、聚合、详情、嵌套关系、批量 ID、媒体、下载和 Job 的认领及提交均执行范围校验。数据标注员仅写本人标注和草稿。用户撤权后下一次业务请求或异步检查即生效。JWT `embed_project_id` 与认证范围取交集，通过绑定项目的显式读/标注白名单，排除组织设置、模型管理和跨项目交付。菜单只控制展示。

内置角色按截图 11 命名。管理员 `admin`、任务管理员 `manager`、数据标注员 `annotator`。存量组织成员按组织管理员、项目创建者或经理、其余成员的优先顺序映射。上线前提交 dry-run 清单，逐组织列出成员、匹配依据、拟分配角色及无法确认的项。未映射或无角色不授予权限。

## 原生入口迁移矩阵

以下是 W0 登记规则，路径模板按仓库 URL 规范匹配。`{provider}` 仅展开已注册存储供应商，路由组的权限按 HTTP 方法与域动作分别生效。原生错误 envelope 和成功响应保留。维护门闩约束所有写入、锁、预测和快照。明确选中范围须在服务端校验。在授权和对象校验后，全项目任务/标注/预测清空返回 `409 PURGE_CONFIRMATION_REQUIRED`，迁往 `POST /projects/{id}/purge-preview` → `POST /projects/{id}/purges`。

| 原生路由 | HTTP 方法与动作 | 授权与范围 |
|---|---|---|
| `/api/projects/` | GET 列表；POST 建项目或旧草稿 | `projects.view`；`projects.create` |
| `/api/projects/counts/` | GET 统计 | `projects.view` 且按范围聚合 |
| `/api/projects/{id}/` | GET 详情；PATCH/PUT 设置；DELETE 项目 | `projects.view`；`projects.change`；`projects.delete`。定开强制下 DELETE 带 `project_name` 时与当前项目名核对（不一致 `409 PROJECT_NAME_MISMATCH`，旧 envelope），项目有排队 / 运行 / 暂停中的 Job 时 `409 MAINTENANCE_LOCKED`，维护门闩持有期间同样拒绝；成功后写入 `project.delete` 审计 |
| `/projects/{id}/settings[/…]`、`/projects/{id}/data[/…]` | GET 页面及深链 | `projects.view`，实际数据调用另行鉴权 |
| `/api/projects/validate/`、`/api/projects/{id}/validate/` | POST XML 校验 | `projects.create` 或当前授权项目 `projects.change` |
| `/api/projects/{id}/summary/`、`label-stream-history/`、`label-stream-counts/`、`sample-task/`、`model-versions/`、`annotators/` | GET 项目摘要/读数据 | `projects.view`，任务、标注与预测字段按对应权限过滤 |
| `/api/projects/{id}/summary/reset/` | POST 缓存重置 | `projects.change` |
| `/api/projects/{id}/next/` | GET 纯读/取锁/旧预测 | `tasks.view`，取锁加 `annotations.create`，预测加 `prelabel.run` + `predictions.manage`。纯读禁止副作用 |
| `/api/projects/{id}/tasks/` | GET 列表；DELETE 全项目任务 | `tasks.view`；`projects.purge` 后返回 409 确认码 |
| `/api/tasks/` | GET 列表；POST 创建 | `tasks.view`；`tasks.create` |
| `/api/tasks/{id}/` | GET 任务；PATCH/PUT 更新；DELETE 单删 | `tasks.view`；`tasks.change`；`tasks.delete`。GET 的旧预测套用 next 的副作用门槛 |
| `/api/tasks/{id}/agreement/`、`/api/tasks/{id}/summary/` | GET 摘要 | `tasks.view` + `annotations.view` |
| `/api/tasks/{id}/annotations/`、`/api/annotations/{id}/` | GET 标注；POST 新建；PATCH/PUT 编辑；DELETE 删除 | 对应 `annotations.view/create/change/delete`，标注员写本人 |
| `/api/tasks/{id}/drafts`、`/api/tasks/{id}/annotations/{annotation_id}/drafts`、`/api/drafts/{id}/`、`/api/annotations/{id}/convert-to-draft` | GET 本人草稿；POST 创建/转换；PATCH/PUT 编辑；DELETE 删除 | 对应 `annotations.view/create/change/delete`。转换另需能修改来源标注 |
| `/api/predictions/`、`/api/predictions/{id}/` | GET 读；POST/PATCH/PUT/DELETE 写 | `predictions.view`；`predictions.manage`，核对 ID 所属任务 |
| `/api/dm/columns/`、`/api/dm/project/`、`/api/dm/projects/{id}/user-options/` | GET DM 读；更新项目状态时按实际动作 | `projects.view` + `tasks.view`；项目状态写入须 `projects.change` |
| `/api/dm/views/`、`/api/dm/views/{id}/`、`/api/dm/views/reset/` | GET 读；POST/PATCH/PUT/DELETE 编辑或重置 | `tasks.view`；共享设置须 `projects.change`，校验视图归属 |
| `/api/dm/actions/`、`/api/dm/actions/{action_id}/form/` | GET 动作或表单；POST 执行动作 | `tasks.view` 加下表动作权限，发现与执行采用同一规则 |
| `/api/projects/{id}/tasks/data-column/` | POST 批改数据列 | `tasks.change` + `projects.change` |
| `/api/projects/{id}/import`、`reimport`、`tasks/bulk/` | POST 导入、重导、批量创建 | `tasks.create`；重导覆盖加 `tasks.change`，嵌套写入按目标对象动作附加权限 |
| `/api/projects/{id}/import/predictions` | POST 导入预测 | `predictions.manage`，验证任务关系 |
| `/api/projects/{id}/imports[/…]`、`reimports[/…]`、`file-uploads`、`/api/import/file-upload/{id}` | GET 读状态/附件；PATCH/PUT/DELETE 附件 | `tasks.view`；实际变更加 `tasks.change`/`tasks.delete`。导入完成回调为提交后的内部事件，复验任务创建权限和幂等性 |
| `/api/storages/*` | GET/POST/PATCH/PUT/DELETE 列表、详情、表单、验证；POST sync | `storages.manage`。导入同步另需 `tasks.create`，导出同步另需 `deliveries.create`，后台同样复验 |
| `/api/ml/`、`/api/ml/{id}`、`/api/ml/{id}/versions` | GET 读；POST/PATCH/PUT/DELETE 写 | `models.view`；`models.manage` + `projects.change` + `models.bind`。端点仅管理者可读 |
| `/api/ml/{id}/train`、`predict/test`、`interactive-annotating` | POST 训练/测试/交互预测 | 训练 `models.manage` + `projects.change`；预测 `prelabel.run` + `predictions.manage`；测试额外 `models.manage`，交互需任务可见 |
| `/api/projects/{id}/export`、`export/formats`、`export/files` | GET 同步导出、格式、私有导出文件 | `deliveries.create` + `deliveries.download`；`deliveries.view`；`deliveries.download` |
| `/api/projects/{id}/exports/`、`exports/{export_id}`、`exports/{export_id}/convert`、`exports/{export_id}/download`、`/api/auth/export/` | GET 列表/详情/下载/认证；POST 创建/转换；DELETE 删除 | `deliveries.view`；下载/认证 `deliveries.download`；创建/转换 `deliveries.create`；删除 `deliveries.manage`。按项目和文件关系 |
| `/data/upload/{filename}`、`/storage-data/uploaded/`、`/data/local-files/`、`/tasks/{id}/resolve/`、`/tasks/{id}/presign/`、`/projects/{id}/resolve/`、`/projects/{id}/presign/` | GET/HEAD 访问原生媒体 | `tasks.view`，真实素材引用与任务范围，短时私有访问 |
| `/api/react-code/token/`、`/api/react-code/resolve/{token}/` | 生成、解析媒体引用 | `tasks.view`，绑定当前有效用户、项目、可见任务及引用 |
| `/api/organizations/`、`/api/organizations/{id}` | GET 读认证组织；POST 创建组织；PATCH/PUT 修改组织 | 有效成员读取当前组织。创建走既有受控开通流程。变更加 `system.users.manage` 且限定当前组织 |
| `/api/users/…`、`/api/organizations/…/memberships[/…]`、`/api/invite`、`/api/invite/reset-token` | GET 组织成员/邀请；POST/PATCH/PUT/DELETE 组织管理 | `system.users.manage`。本人账号能力保持本人路径，邀请接受按现有邀请流程验证 |
| `/api/webhooks/…` | GET/POST/PATCH/PUT/DELETE 配置 | 项目 webhook 用 `projects.change`，组织级配置用 `system.users.manage`；校验归属 |
| `/admin/…`、`/django-rq/…` | 运维读写 | 独立运维权限、网络及账户控制，业务角色不授予入口 |

## DM 动作分派

动作 ID 来自 `label_studio/data_manager/actions/` 的 `entry_point` 注册。以下规则用于执行和 UI 元数据，保护模式下未知路由、方法或动作拒绝。登录和健康的公开路径经显式 allowlist 登记。

| 动作 ID | 附加权限与限制 |
|---|---|
| `next_task` | 取标注锁须 `annotations.create`，潜在预测限制同 `/next/` |
| `retrieve_tasks_predictions` | `prelabel.run` + `predictions.manage`，定开绑定启用后协调为唯一执行者 |
| `predictions_to_annotations` | `predictions.view` + `annotations.create`，必要时 `annotations.change`，走共享 Task 锁 |
| `delete_tasks` | 明确选中须 `tasks.bulk_delete`；全项目 `projects.purge` 后拒绝并返回确认码 |
| `delete_tasks_annotations` | 明确选中须 `annotations.delete` 且检查本人/管理范围；全项目同上 |
| `delete_tasks_predictions` | 明确选中须 `predictions.manage`；全项目同上 |
| `add_data_field` | `tasks.change` + `projects.change`，异步分片复验 |
| `remove_duplicates` | `tasks.bulk_delete` + `annotations.change` + `projects.change`，仅明确选中且验证全部受影响对象 |
| `cache_labels` | `annotations.view` + `tasks.change` |
| `propagate_annotations` | `annotations.view` + `annotations.create`，编辑既有标注时加 `annotations.change` |
| `rename_labels` | `annotations.change` + `projects.change`，同样保留原 feature flag 门槛 |
