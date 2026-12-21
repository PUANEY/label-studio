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

### `ls_ml`：只承诺健康

`ls_ml` 目前**只承诺健康状态**：可以登记、可以探测、可以在列表与详情里看到 `healthy/unhealthy/stale`
与耗时。`/setup` 未给出可用能力时能力保持 unknown（`health` 正常但 `capabilities` 为空），
该端点**不可绑定**（`compatibility` 返回 `CAPABILITIES_UNKNOWN`）。只有 `native_v1` 报告了模态、
控件类型与交互模式的模型才能通过兼容检查并用于启用预标注；不要对 `ls_ml` 宣称兼容性或预标注支持。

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

`GET /projects/{id}` 与 `POST /projects` 响应中的 `model_binding` 按 W0 契约返回 `BindingValue`：
调用者没有 `models.view` 时恒为 `null`（不泄露绑定了哪个模型）。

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

## 标签映射与受控别名

`propose_label_map` 只做**精确匹配**与运维受控别名表 `MZS_MODEL_LABEL_ALIASES`
（`{alias: canonical}`，settings 或 JSON 环境变量）的匹配，不做自由翻译，也不改写项目标签。

- 别名表**双向**读取：模型类别等于 `alias` 时补上 `canonical`，等于 `canonical` 时补上 `alias`；
  只走一跳，链条不会把匹配扩大到未直接命名该类别的条目。
- 一个模型类别命中**多个**项目标签（含「精确标签 + 别名标签」并存）即报 `AMBIGUOUS_LABEL`，
  绝不自动二选一；只能由人工显式 `label_map` 决定。无法匹配的报 `UNMAPPED_LABEL`。

## 项目创建（原子绑定）

`POST /projects` 的 `prelabel` 可带 `model_id` / `label_map` / `expected_endpoint_revision`：

- `enabled=true` 且没有 `model_id` 仍返回 `409 PRELABEL_UNAVAILABLE`，**不写伪绑定**（M1 行为保持）。
- `enabled=false` 时提交任一绑定字段返回 `400`。
- `enabled=true` 额外要求 `models.view` + `models.bind` + `prelabel.manage`，
  `auto_accept=true` 另需 `prelabel.auto_accept`；缺权限返回 `403`。
- 校验与 `PUT /projects/{id}/model-binding` 同一套门禁：同租户模型（否则 `404`）、可用性
  （`MODEL_UNAVAILABLE`）、提交的 `expected_endpoint_revision`（`MODEL_REVISION_CHANGED`）、
  提交的 XML 与能力（`INCOMPATIBLE_CONFIG` 422，含策略触发模式）。
- 项目、profile、绑定、策略与审计同处一个事务：任何一步失败整体回滚，不留半个项目。

## M1 兼容

B2 的项目创建路径在未提交兼容模型时未改动：没有 `model_id` 的 `prelabel.enabled=true` 仍返回
`409 PRELABEL_UNAVAILABLE`，不写伪绑定。
