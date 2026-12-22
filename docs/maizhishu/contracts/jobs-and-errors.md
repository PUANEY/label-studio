# Job 状态与错误字典

## 状态及操作

| 状态 | 面板分类 | 发起人动作的状态前提 | 后台转移 |
|---|---|---|---|
| `queued` | 进行中 | pause（仅预标注）→ paused；cancel → canceled | running |
| `running` | 进行中 | pause（仅预标注）→ pausing；cancel → canceling | succeeded、partial_failed、failed |
| `pausing` | 进行中 | cancel → canceling | paused（到检查点） |
| `paused` | 已暂停 | resume（仅预标注）→ queued；cancel → canceled | — |
| `canceling` | 进行中 | — | canceled（到检查点） |
| `canceled` | 已终止 | retry → queued；dismiss | — |
| `succeeded` | 已完成 | dismiss | — |
| `partial_failed` | 部分失败 | retry → queued；dismiss | — |
| `failed` | 失败 | retry → queued；dismiss | — |

- `allowed_actions` 是当前用户的动作结果。执行时重新验证组织、资源范围、权限、版本及状态；进度轮询仅在页面可见时运行，活动/展开时建议 3–5 秒，自适应退避。
- `retry` 按域复核并开启新 attempt，retry/resume 增长 generation。维护进入不可逆阶段后撤下 cancel，只恢复未完成分片。提交与成品发布检查当前 lease、generation、授权及维护门闩；发布在事务内于领域写入之后再次校验 lease 截止时间，超时则整笔回滚（含领域写入与计数），不会提交无人持有的结果。永久错误不自动退避重发。受理与 `retry` 共用同一准入检查（条目上限、预标注批处理互斥、清理门闩可用性）。自动重试按人工运行计数：单次人工运行内最多 `MZS_JOB_MAX_ATTEMPTS-1` 次自动重试且退避有界；人工 `retry`/`resume` 开启新的运行并重新给满自动重试预算。
- `processed = succeeded + failed + skipped`。取消的剩余项单独记录终止原因，已提交结果保留。交付阶段为 `snapshot → convert → package → publish`，仅成功显示 100%。
- `not_captured` 暂态首捕失败可重抓并更新时间；`available` 重试沿用原快照；`expired` 仅允许重新创建。`SOURCE_CHANGED` 需核查素材并新建交付。未发布、下架或到期的产物不可下载。
- Redis 暂断时已受理 Job 保持 queued，Outbox 恢复派发。`dismiss` 及 `dismiss-terminal` 只隐藏当前用户视图。维护 Job 仅显式查询，模型连接检查走单独接口。`result_ref` 通过前端白名单解析为站内路由。

## HTTP 错误

JSON 错误使用 `{ "error": { "code": "INVALID_PARAMETER", "message": "…", "fields": {}, "request_id": "…" } }`，`fields` 可省略。前端用 `code` 翻译，未知 code 回退到通用提示并保留 request ID。旧 API 保留原 envelope。

| HTTP | `error.code` | 处理 |
|---|---|---|
| 400 | `INVALID_PARAMETER` | 修正字段、请求头、空或无效选择 |
| 401/403 或现有登录处理 | `AUTHENTICATION_REQUIRED` | 登录或刷新凭证，兼容现有 Session 行为 |
| 403 | `PERMISSION_DENIED` | 刷新 access，撤下动作 |
| 404 | `NOT_FOUND` | 对象不存在、不可见、产物不可用共用 |
| 409 | `VERSION_CONFLICT` | 刷新当前资源及 If-Match |
| 409 | `IDEMPOTENCY_CONFLICT` | 同键请求异体，新操作使用新键 |
| 409 | `INVALID_JOB_STATE` | 刷新 Job 和可执行动作 |
| 409 | `MODEL_REVISION_CHANGED` | 重做兼容检查，再提交 endpoint revision |
| 409 | `MODEL_BOUND` | 先解除绑定再删除，可先禁用 |
| 409 | `MODEL_UNAVAILABLE` | 检查模型健康、启用及配置修订 |
| 409 | `PRELABEL_UNAVAILABLE` | M1 创建项目只能保存关闭态 |
| 409 | `PRELABEL_DISABLED` | 停止提交新运行，保留已提交结果 |
| 409 | `POLICY_VERSION_CHANGED` | 重做预览或明确采用新配置 |
| 409 | `MAINTENANCE_LOCKED` | 等维护完成或活动 Job 结束后重新发起；系统不自动排队 |
| 409 | `MAINTENANCE_LATCH_LOST` | 清理 Job 的项目门闩已被释放或已属于另一个 Job：重新 `purge-preview` → `purges` |
| 409 | `PURGE_CONFIRMATION_INVALID` | 重新预览并核对项目名 |
| 409 | `PURGE_CONFIRMATION_REQUIRED` | 旧 API 全项目清空迁移到 `/purge-preview` → `/purges` |
| 409 | `PROJECT_NAME_MISMATCH` | 旧 API `DELETE /api/projects/{id}/` 在定开强制下收到 `project_name` 且与当前项目名不一致（含空值）：刷新后重新输入；未带 `project_name` 的 SDK 调用保留原生行为 |
| 409 | `SNAPSHOT_EXPIRED` | 新建交付 |
| 409 | `SOURCE_CHANGED` | 核查素材源后新建交付 |
| 409 | `LAST_ADMIN_REQUIRED` | 保留至少一个有效组织管理员 |
| 409 | `SYSTEM_ROLE_PROTECTED` | 内置角色不可停用、删除或更改角色 key。内置 `admin` 权限不可修改，`manager` 和 `annotator` 权限可修改。 |
| 409 | `ROLE_HAS_MEMBERS` | 先移除角色下的成员，再删除角色 |
| 409 | `SYSTEM_MENU_PROTECTED` | 内置菜单节点不可删除或停用，前端禁用对应操作 |
| 409 | `MENU_NOT_EMPTY` | 先移动或移除子节点 |
| 422 | `INCOMPATIBLE_CONFIG` | 修正 XML、能力和标签映射 |
| 422 | `UNSUPPORTED_FORMAT` | 刷新项目格式能力并修正媒体选项 |
| 422 | `INELIGIBLE_TASKS` | 修正授权范围内不可交付的任务选择 |
| 429 | `RATE_LIMITED` | 等待后重试，优先使用 Retry-After |
| 503 | `PERSISTENCE_UNAVAILABLE` | 未确认受理，使用原幂等键重试 |

Job `error_code` 可包含上述持久错误及执行原因。`UPSTREAM_TEMPORARY` 表示有限退避后仍服务超时/暂断，`ACCESS_REVOKED` 表示执行时失去权限，`INPUT_REVISION_CHANGED` 表示输入更新需要重新确认，`CONVERSION_FAILED` 表示导出转换失败。临时错误可按域重试。`SOURCE_CHANGED`、`SNAPSHOT_EXPIRED`、撤权及永久配置错误需先处理成因。任务未进入计划可计 skipped，例如 `NO_LONGER_ELIGIBLE`、`PREDICTION_EXISTS`。取消剩余项记录 `CANCELED_BY_REQUEST`。

## 维护 Job 与项目门闩

清理 Job（`kind=maintenance`）受理时即持有项目维护门闩：`ProjectProfile.maintenance_state` 置为 `queued`，原生写入和新的清理返回 `409 MAINTENANCE_LOCKED`。worker 只处理仍为 pending 的分片，每个分片在同一事务内按 `组织 → 项目门闩 → 项目 → Task 行（ID 递增）→ Job` 加锁，先复核冻结的 `task_revision`，再进入不可逆阶段（`irreversible=true`、`phase=purge`、门闩 `purging`）并删除。

| 分片内对象状态 | `state` | 含义 |
|---|---|---|
| `NO_LONGER_ELIGIBLE` | skipped | 任务在执行前已不存在，无需删除 |
| `INPUT_REVISION_CHANGED` | failed | 加锁复核发现任务的 `updated_at` 与确认时冻结的修订不一致：不删除、不计 skipped，需重新预览并确认 |
| `CANCELED_BY_REQUEST` | canceled | 不可逆阶段前取消，剩余项不再执行 |

- **门闩只在 Job 完成的同一事务释放**。分片内只要有 failed 项，Job 以 `partial_failed` 或 `failed` 结束，不会显示成功；此时状态确定，门闩随 Job 完成释放，未删除的任务重新走 `purge-preview → purges`。
- **失败即关闭，但只回滚失败的分片**。已提交的分片不会恢复：保持已删除，进度中的 `processed` / `succeeded` 记录已提交数量，可通过 `project.purge.*` 审计核对。分片异常（`JOB_EXECUTION_FAILED`）时当前分片整体回滚，不留下部分删除；worker 失去围栏同样回滚当前分片；执行前关闭清理开关（`PURGE_DISABLED`）、快照无效（`INVALID_PURGE_SNAPSHOT`）以及不可逆前的取消不进入删除。只有当该 Job 尚无任何已提交分片时，失败才等价于「不删除任何数据」。以上情形都保持门闩，直到运维确认 Job 已终态后执行 `mzs_clear_maintenance_gate`。
- **重试准入**。受理与 `retry` 共用同一准入检查（`mzs.project_ops.admission.purge_admission`）：清理开关必须开启、门闩必须空闲（受理）或仍由该 Job 持有（重试）、项目内不得有其它活动 Job。门闩已被 `mzs_clear_maintenance_gate` 释放或已指向另一个 Job 时，`retry` 返回 `409 MAINTENANCE_LATCH_LOST`，不会排队一个注定失败的 worker；此时旧 Job 不得重试，未完成的范围需要重新 `purge-preview → purges` 预览并受理新 Job。
- **恢复**。`retry` 及重新投递只从最后一个已提交分片之后继续，已提交分片不重复执行且可通过 `project.purge.*` 审计核对；进入不可逆阶段后不再提供 cancel。重试不会重新冻结修订，`INPUT_REVISION_CHANGED` 的任务只能重新确认。
- **默认关闭**。`MZS_PROJECT_PURGES_ENABLED` 默认 `false`，且需同时启用权限强制。原生写入口中仅经 `LegacyAccessMixin` 解析到单一对象的写请求会检查门闩，且检查是写入事务外的提前拒绝；导入、存储同步、DM 批量动作与视图写入、`/api/tasks/` 与 `/api/predictions/` 的创建、`/next/` 占锁、ML 与 webhook 预测以及后台任务尚未纳入同一事务的门闩检查，其中不更新 `Task.updated_at` 的路径（草稿、任务锁、批量更新、新建任务）也不会被修订复核识别。这些入口完成事务内挂钩前不开放破坏性清理。
