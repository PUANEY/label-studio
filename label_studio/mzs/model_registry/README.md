# B4 模型仓库 / Model registry

`mzs/model_registry/` 实现架构 §4、§5.1、§6.3 与 W0 契约中 B4 的**后端**部分：模型登记、连通检查、
兼容检查、项目绑定与预标注策略。预标注 worker（`mzs/prelabel/`，由另一位同事拥有）通过本模块
定义的约定消费模型，**不直接读表**。

## 约定：ModelEndpoint / ModelBinding

| 概念 | 位置 | 说明 |
|---|---|---|
| `ModelEndpoint` | `models.py` | 组织内登记的推理目标。`endpoint_revision` 在连接配置（`endpoint`/`adapter`/`model_key`/`credential_ref`）变化时递增；健康状态与绑定都按修订生效。 |
| `ProjectModelBinding` | `models.py` | 每项目至多一条（`project` 为主键）。冻结 `config_digest`（`sha256(label_config)`）、`validated_endpoint_revision`、`model_version`、`capabilities_digest`；漂移时置 `requires_revalidation`。 |
| `ModelCheck` | `models.py` | 一次针对某个 `endpoint_revision` 的探测记录，`message` 只含脱敏诊断。 |
| `BoundModel` | `services.py` | worker 消费的数据类：`endpoint`/`adapter`/`model_key`/`credential_ref`/`model_version`/`capabilities`/`label_map`/`config_digest`/`endpoint_revision`。 |

### worker 入口

```python
from mzs.model_registry.services import ModelUnavailable, runnable_binding
from mzs.model_registry.outbound import credential_header, request

try:
    bound = runnable_binding(project, mode='batch')      # 'batch' | 'interactive'
except ModelUnavailable as exc:
    ...  # exc.code ∈ PRELABEL_DISABLED / PRELABEL_UNAVAILABLE / MODEL_UNAVAILABLE /
         #            MODEL_REVISION_CHANGED / INCOMPATIBLE_CONFIG
headers = credential_header(bound.credential_ref)        # 运行时从环境读取，永不落库
response = request(bound.endpoint, '/v1/predict', method='POST', payload=payload,
                   credential_ref=bound.credential_ref)  # 复用同一套出站防护
status, data = response.status, response.data            # status_code 为别名
```

`request()` 返回 `Response(status, data)`；地址不在允许列表时抛 DRF `ValidationError`（永久性配置错误），
其余出站限制失败抛 `ProbeError`（`code` 为脱敏原因码）。

`runnable_binding` 在以下任一情况拒绝运行：策略未启用、无绑定、模型被禁用/失联/健康过期、
绑定需要重新验证、项目 `label_config` 与验证时不一致、模型不支持该交互模式。

## 出站防护（`outbound.py`）

- 只允许**运维配置的精确 origin**：`MZS_MODEL_ALLOWED_ORIGINS`（`scheme://host[:port]` 列表或逗号分隔）。
  空列表 = 全部拒绝；`endpoint` 不得带 userinfo/query/fragment/编码路径。
- **不跟随重定向**（3xx 视为失败）、`trust_env=False`（忽略代理环境变量）、`max_retries=0`。
- **有界**：`MZS_MODEL_CONNECT_TIMEOUT`（默认 2s）、`MZS_MODEL_READ_TIMEOUT`（默认 5s）、
  `MZS_MODEL_MAX_RESPONSE_BYTES`（默认 64 KiB，超限即失败）。
- **凭证**：`credential_ref` 只是环境变量名，必须出现在 `MZS_MODEL_CREDENTIAL_ENV` 允许列表中；
  值只在调用时读取并作为 `Authorization: Bearer` 发送，不入库、不回显、不进日志与错误信息。
- 适配器：`native_v1` 探测 `GET /health/ready` + `GET /v1/version`；`ls_ml` 探测
  `GET /health` + `GET /setup`（可选 `GET /versions`），能力缺失时保持 unknown（不可绑定）。
- 网络 I/O 一律在写事务**之外**执行，事务内只落库探测结果。

## HTTP 接口（`/api/mzs/v1`）

| 方法与路径 | 权限 | 说明 |
|---|---|---|
| `GET/POST /models` | `models.view` / `models.manage` | 列表 `q,adapter,status`；创建需 `Idempotency-Key`，保存即做一次连通检查。 |
| `GET/PATCH/DELETE /models/{id}` | `models.view` / `models.manage` | `endpoint` 仅 `models.manage` 可见；写入需 `If-Match`；已绑定删除返回 `409 MODEL_BOUND`。 |
| `POST /models/{id}/checks` | `models.manage` | 202 返回 `check_id`；健康检查不进业务 Job 面板。 |
| `GET /models/{id}/checks/{check_id}` | `models.manage` | 状态与脱敏说明。 |
| `POST /models/{id}/compatibility` | `models.view`（`project_id` 另需 `projects.view`） | `{project_id}` 或 `{label_config}`，可附 `label_map`。 |
| `GET/PUT /projects/{id}/model-binding` | `projects.view`+`models.view` / `projects.change`+`models.view`+`models.bind` | `model_id:null` 解绑；写入重验 XML、同租户、能力、健康与修订。 |
| `GET/PUT /projects/{id}/prelabel-policy` | `projects.view` / `projects.change`+`prelabel.manage`（`auto_accept` 另需 `prelabel.auto_accept`） | 启用时必须存在可用绑定。 |

`If-Match`：模型用自身 `version`；绑定用 `GET /projects/{id}` 的 `project.version`（`ProjectProfile.version`，
绑定写入会递增）；策略用 `policy.version`。

### 相对 W0 契约的增量字段

`Binding` 响应在 W0 的 `model_id/config_digest/endpoint_revision/model_version` 之外增加两个**只增字段**：
`label_map`（供 F3 与 worker 展示/消费）与 `requires_revalidation`（版本或能力漂移后的重新验证标记）。
其余响应严格按 W0。

### 错误码

`MODEL_BOUND`、`MODEL_UNAVAILABLE`、`MODEL_REVISION_CHANGED`、`PRELABEL_UNAVAILABLE`、`INCOMPATIBLE_CONFIG`(422)、
`VERSION_CONFLICT`、`IDEMPOTENCY_CONFLICT`、`MAINTENANCE_LOCKED`、`PERSISTENCE_UNAVAILABLE`(503)；
其余为 `INVALID_PARAMETER`(400) / `PERMISSION_DENIED`(403) / `NOT_FOUND`(404)。

## 周期检查

健康检查复用 `mzs_model_check` 队列，不进入 B3 业务 Job：

```bash
python manage.py mzs_check_models [--organization <id>] [--include-disabled]
```

## M1 兼容

B2 的项目创建路径未改动：没有兼容绑定时 `prelabel.enabled=true` 仍返回 `409 PRELABEL_UNAVAILABLE`，
不写伪绑定。
