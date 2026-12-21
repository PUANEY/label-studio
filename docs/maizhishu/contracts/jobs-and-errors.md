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
- `retry` 按域复核并开启新 attempt，retry/resume 增长 generation。维护进入不可逆阶段后撤下 cancel，只恢复未完成分片。提交与成品发布检查当前 lease、generation、授权及维护门闩。永久错误不自动退避重发。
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
| 409 | `MAINTENANCE_LOCKED` | 等待维护完成或活动工作收敛 |
| 409 | `PURGE_CONFIRMATION_INVALID` | 重新预览并核对项目名 |
| 409 | `PURGE_CONFIRMATION_REQUIRED` | 旧 API 全项目清空迁移到 `/purge-preview` → `/purges` |
| 409 | `SNAPSHOT_EXPIRED` | 新建交付 |
| 409 | `SOURCE_CHANGED` | 核查素材源后新建交付 |
| 409 | `LAST_ADMIN_REQUIRED` | 保留至少一个有效组织管理员 |
| 409 | `SYSTEM_ROLE_PROTECTED` | 内置管理员角色不可删除或停用 |
| 409 | `SYSTEM_MENU_PROTECTED` | 内置菜单节点不可删除或停用，前端禁用对应操作 |
| 409 | `MENU_NOT_EMPTY` | 先移动或移除子节点 |
| 422 | `INCOMPATIBLE_CONFIG` | 修正 XML、能力和标签映射 |
| 422 | `UNSUPPORTED_FORMAT` | 刷新项目格式能力并修正媒体选项 |
| 422 | `INELIGIBLE_TASKS` | 修正授权范围内不可交付的任务选择 |
| 429 | `RATE_LIMITED` | 等待后重试，优先使用 Retry-After |
| 503 | `PERSISTENCE_UNAVAILABLE` | 未确认受理，使用原幂等键重试 |

Job `error_code` 可包含上述持久错误及执行原因。`UPSTREAM_TEMPORARY` 表示有限退避后仍服务超时/暂断，`ACCESS_REVOKED` 表示执行时失去权限，`INPUT_REVISION_CHANGED` 表示输入更新需要重新确认，`CONVERSION_FAILED` 表示导出转换失败。临时错误可按域重试。`SOURCE_CHANGED`、`SNAPSHOT_EXPIRED`、撤权及永久配置错误需先处理成因。任务未进入计划可计 skipped，例如 `NO_LONGER_ELIGIBLE`、`PREDICTION_EXISTS`。取消剩余项记录 `CANCELED_BY_REQUEST`。
