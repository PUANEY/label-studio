# 迈智数 × Label Studio 定开：规格、架构与开工拆分

**基线：** `develop@a773baa20`，现有 Label Studio Community / LSO。**文档状态：** 开工建议 v1；路径标为「新增」或 API 使用 `/api/mzs/v1` 的均为拟议契约，不是现有功能。仅产出方案，未修改业务代码、配置或数据库。客户《迈智数开发内容.md》与 `screenshots/01–16` 已逐项对照。文字定义验收目标，截图补充操作入口及形态；截图示例金额、耗时、总数和措辞不作为 SLA 或事实数据。

## 1. 结论与交付顺序

**保留 Label Studio 的多模态编辑器、XML 模板、任务/标注/预测、导入导出和登录组织；在原 Django/DRF + React/Nx 工程内加定开域。仅推理单独部署。** 建议用 PostgreSQL 保存业务任务、异步进度和权限，Redis/RQ 只投递执行任务，私有对象存储或受控共享卷保存交付产物。不能把现有 OSS 的登录校验当角色权限，也不能把原生导出直接视为始终异步。

- **M0 基础契约**：锁定权限、接口与任务状态，起 PostgreSQL、Redis、worker、私有存储；前端按合同 mock，推理按 CPU fixture 开始；文档并行。
- **M1 人工链路**：品牌/主题/双语、首页、两步建项目、数据管理与专注工作台；上线前旧入口 RBAC 必须覆盖。保留原生独立导入/导出链路。
- **M2 智能链路**：模型仓库与兼容检查、独立推理、手动/导入同步/打开任务三种触发、单条 AI、后台处置；自动采纳可实现但默认关，验收放行前不将其计入生产完成量。
- **M3 交付验收**：交付中心、统一任务中心全量接通、目标环境适配、首次安装/更新/扩容/HTTPS/巡检/回滚演练。M2 和 M3 在契约和目录上可并行，但后端目前只有鸡你太美一名主责，默认按 §7 的后端关键路径排期；新增工程人手才实际并行。

## 2. 11 项考核点与代码落点

| # / 能力 | 判断 / 截图验收 | 现有证据与拟议落点 |
|---|---|---|
| 1 全局体验 | **改造+复用**。01、16：品牌、折叠导航、面包屑和加载占位，账号菜单含主题、语言、快捷键和退出。验收深/浅 × 中/英，React 壳、DM、编辑器、登录及关键系统提示一致。 | `web/apps/labelstudio/src/components/Menubar/Menubar.jsx:16,62` 已接 `ThemeToggle`、面包屑与快捷键弹窗；`web/libs/ui/src/lib/ThemeToggle/ThemeToggle.tsx:13,42` 原有本机偏好和 root 属性；`web/libs/ui/src/tokens/colors.prefix.css:141` 已有暗色 token。新增同源统一 locale 初始化、跨包字典和 Django 登录页 locale；保留现有快捷键机制。 |
| 2 首页概览 | **改造首页、新增统计服务**。01：四卡、最近项目、14 日新增趋势、跳转及新建。 | `web/apps/labelstudio/src/pages/Home/HomePage.tsx:57–90` 已是 React 首页，拉项目与访问记录而非全局聚合。新增 `label_studio/mzs/overview/` 与 `GET /api/mzs/v1/overview`，分页不可用于统计。 |
| 3 项目管理 | **改造+复用**。02/03/05/06：搜索、状态、进度、创建人/时间、两步新建、智能配置、设置弹窗及危险清理。 | `label_studio/projects/api.py:95,151–241,975–1014` 已有搜索/计数/整项目任务清理；`projects/models.py:85–140` 有计数字段和默认软删过滤；`web/apps/labelstudio/src/pages/CreateProject/CreateProject.jsx:17–72` 是命名/导入/配置三标签和服务端草稿；`pages/Settings/DangerZone.jsx:91–109` 的三类清理按钮实际禁用。改 `pages/Projects/`、`CreateProject/`、`Settings/`；新增原子创建、显示状态、受控清理。 |
| 4 标注工作台 | **改造宿主、复用核心**。14/15：开始标注/行内进入、返回/关闭、上一条下一条、列表、状态筛选、源数据、删除、AI 按钮、标签与信息/历史/区域/关系面板。 | `web/apps/labelstudio/src/pages/DataManager/initializeDataManager.js:9–46` 装配全局 DM、`/api/dm`、快捷键及编辑器选项；`web/libs/datamanager/src/sdk/lsf-sdk.js:86,385` 持有编辑器及退出；`web/libs/editor/src/LabelStudio.tsx:49` 是现有实例入口；`label_studio/tasks/urls.py:13–32` 原生任务、草稿及标注接口。专注模式在现挂载点控制，避免双实例。 |
| 5 模型仓库 | **新增组织目录与绑定**；复用适配协议。04：模型地址、适配器、任务类型、版本、状态/耗时、刷新、绑定、编辑、删除。 | `label_studio/ml/models.py:38–126` 的 `MLBackend` 外键是项目，`label_studio/ml/api.py:69–105` 为项目后端；`web/apps/labelstudio/src/pages/Organization/Models/ModelsPage.tsx:8–19` 的 `/models` 实际是空态页，且 `label_studio/ml_models/models.py` 已存在 Prompt/第三方版本/ModelRun 数据域，不等于新仓库。新增 `mzs/model_registry/`，页面复用 `/models` 路由和布局，不复用 Prompt 清单的数据模型。 |
| 6 智能预标注 | **新增编排，复用预测/标注副作用**。03/06/07/14/15：默认未标且无预测，支持选中、全部未标、全部含已标；覆盖仅影响预测；开关、三种触发、显示过滤、自动采纳、控制及单条 AI。 | `label_studio/data_manager/functions.py:372` 已执行预测；`label_studio/tasks/models.py:1165–1231` 有预测结果、来源及分数，但基础归一化不完整校验 XML；`label_studio/data_manager/actions/predictions_to_annotations.py:15–58` 有转标注并触发副作用，未实现本项目的置信/并发策略。新增 `mzs/prelabel/`，统一三种入口，不修改现有预测数据格式。 |
| 7 独立 ML 推理 | **新增、可独立部署**；无截图。04 提供 YOLO 系列视觉任务方向，模型名与实际 runtime 必须分开展示。 | 原生是外部客户端，`label_studio/ml/api_connector.py:25–40,63–69` 已规定 `health/setup/predict/versions` 并有受控 HTTP 机制。新增 `services/mzs-inference/`，不访问 Django DB，独立镜像、健康探针、版本与中英文标签映射。 |
| 8 数据集交付 | **新增跨项目管理，复用导出与转换**。08：编号/名称/项目/格式/状态筛选，大小、校验值、包/清单下载和取消/重试/删除。 | `label_studio/data_export/api.py:377–418` 的 Export 仅按项目；`data_export/mixins.py:399–425` 无 Redis 会同步；`data_export/tests/export.tavern.yml:169,226,349` 覆盖 `YOLO_WITH_IMAGES` 和 `ASR_MANIFEST`，因此先做项目格式能力探测，不重写这些转换。新增 `mzs/delivery/` 及 `pages/DeliveryCenter/`。 |
| 9 全局任务中心 | **新增聚合 UI，复用定开任务底座**。09：顶栏铃铛、活动数、分类筛选、刷新、详情/结果跳转及清理已完成。 | 现有 `MLBackendPredictionJob`（`label_studio/ml/models.py:436`）和 `Export.Status`（`label_studio/data_export/models.py:29–34`）为独立数据域；不拼接 RQ 状态。新增 `mzs/jobs/` 和 `components/TaskCenter/`；预标注/交付共享状态/权限，任务清理不删除交付文件。 |
| 10 系统管理与权限 | **新增角色/菜单/组织用户管理，复用账号与成员**。10–13：用户检索/状态/角色，角色启停与授权树，菜单目录/页面/按钮树。 | `label_studio/organizations/models.py:34–83` 原生是成员与软删；`core/permissions.py:72–84` 默认规则是 `is_authenticated`，`core/api_permissions.py:4–6` 委托对象；`projects/mixins.py:85–89` 按 LSO 单组织假设检查已撤销成员。新增 `mzs/access/`、`pages/System/`，菜单只控制展示，旧 API 同步加细粒度授权。 |
| 11 运维与安全 | **新增正式生产配置及脚本，复用镜像、入口和 Nginx**；无截图。 | `docker-compose.yml:1–67` 是 Nginx、应用、PostgreSQL 示例，无 Redis/worker，DB 示例使用 `trust`；`label_studio/core/settings/base.py:397–431` 默认关闭 Redis，但已有 RQ 队列框架；`deploy/docker-entrypoint.d/app/30-run-db-migrations.sh` 有启动迁移。新增 `deploy/mzs/` 与 `scripts/mzs/`，生产隔离、显式一次性迁移，不能原样复制示例配置。 |

证据清单中的省略前缀只用于表内阅读：Django `projects/`、`core/` 等均以 `label_studio/` 开头；应用 `pages/`、`components/` 均位于 `web/apps/labelstudio/src/`。源码检索由 `codegraph query` / `files` / `callers` 定位，再读源文件；不存在或未接通的能力未按符号名宣称可用。

## 3. 架构与模块边界

```mermaid
flowchart LR
  B[浏览器：React 壳 / DM / 编辑器] -->|同源 Session + CSRF| D[Django：旧 API + 定开 API]
  D --> P[(PostgreSQL：LS 数据 / 权限 / Job + Outbox)]
  X[定开调度器：投递与恢复] --> P
  X --> Q[(Redis / RQ)]
  Q --> W[推理 / 交付 / 维护 worker]
  W --> P
  W --> S[(私有素材 / 交付存储)]
  W -->|服务鉴权 + 限时素材引用| I[独立推理 / CPU · CUDA · 厂商适配]
  D -->|每次授权后下载| S
```

- **既有 Django 拥有业务数据**：继续用 `Project/Task/Annotation/Prediction/OrganizationMember`，不用新表镜像。新增一个 Django app `label_studio/mzs`，下分 `access`, `overview`, `project_ops`, `model_registry`, `prelabel`, `delivery`, `jobs`，各域有 API/serializer/service；共同模型由 app 按域组织并有一个显式迁移序列。`core/urls.py` 注册 `/api/mzs/v1/` 和新页面直达的显式登录 SPA 路由；保留现有 `/projects/<id>/data`、设置与 SDK 入口。`web/apps/labelstudio/src/config/ApiConfig.js` 登记定开接口，`pages/index.js`、`providers/RoutesProvider.jsx` 管注册不执行后端权限。
- **调度与状态**：采用事务 Outbox，而非仅 `on_commit` 直接入 Redis（提交和 broker 之间会丢任务）。定开队列 `mzs_prelabel_interactive`（单条/打开）、`mzs_prelabel_batch`、`mzs_delivery`、`mzs_maintenance`；独立并发预算，长批量不会堵编辑器。RQ 消息只带业务 ID、dispatch generation，不带个人数据/凭证。PG 是进度和产物真相；供应链受控，Redis 不对外开放，只有可信 worker/dispatcher 可写。生产设置显式启用/验证 Redis；遗留功能随 Redis 开启从同步变异步的行为要回归，并为其实际使用的原生队列配置 worker，不能只起定开队列。
- **外部推理**：推理仅从白名单对象存储/受控媒体网关取一次性或短期素材，一请求只授权一个归属范围，原平台管理员 token、session、存储主密钥不外传。服务部署、加速器、权重和运行时可独立升级；未就绪只阻塞智能能力。兼容现有 LS ML 服务用单独 adapter，不强迫改造所有老连接。
- **不选** 全站重写或拆全套微服务（重复多模态、导入与授权逻辑）；不只套 UI（旧接口、状态和长任务不满足验收）；不新引入 Celery/Kafka（已有 RQ，只需补持久工作状态与可修复投递）；不直接用现有 `MLBackend` 做仓库或 `Export` 做全局 Job（各自作用域及生命周期不合适）。首发交付中心按截图跨项目统一管理、每份包只对应一个项目，不承诺混合多个 XML 的单一交付包。

## 4. 前后端接口契约（提议冻结于 M0）

除特别说明，以下路径相对于 `/api/mzs/v1`，不带末尾 `/`。JSON 使用 `snake_case`；LS 既有 ID 保持整数，定开 Job/Delivery 以 UUID 标识，显示编号另有唯一 `PL-…/DL-…`。分页为 `?page=1&page_size=20`（项目默认 30，上限 100），`{count,results,next,previous}`，排序有稳定 ID 第二键。稳定枚举和 `error.code` 给前端本地化，非 2xx 为 `{error:{code,message,fields?,request_id}}`；旧 API 错误形态不改。缺认证遵循现有认证行为（前端按登录/403 区分），有认证无动作授权为 403；不可见对象为 404；过期版本、非法状态或幂等键异体为 409；非法参数 400，不兼容 422，限流 429，无法持久化 503。异步受理 202，不等于完成；Job 记录已提交但 Redis 暂断时仍是 queued，面板提示待恢复。创建/重试/危险操作传 `Idempotency-Key`，控制与配置编辑传 `If-Match` 的资源版本，重复完全相同的已接受请求先重放结果，再判断版本。

| 接口 | 请求 / 响应和约束 |
|---|---|
| `GET /me/access` | `{organization_id,user_id,permissions,menu_tree,access_version}`；菜单 `{id,type,key,parent_id,title_zh,title_en,route_key,permission,order}`，只下发可见项；无角色返回空权限，不 fallback 到管理员。`GET/PATCH /me/preferences` `{theme:light\|dark\|system, locale:zh-CN\|en-US}`；同源启动首屏用已有本地 theme 与 locale cookie 快照快读，再和账户值对齐；logout 清应用作用域缓存。只翻译产品界面和内建模板展示名，不改用户数据、XML 标签 value 或模型输出语义。 |
| `GET /overview` | `{project_count,active_project_count,task_count,finished_task_count,completion_rate,storage:{bytes,file_count,as_of,coverage},recent_projects:[ProjectSummary],trend:[{date,task_count}],as_of,timezone}`。与项目列表共用范围/口径，返回 14 个含零自然日；空数据支持 `completion_rate:null`；未知存储 `bytes:null` 不冒充 0。拥有 `dashboard.view` 的人仍只能看到对其授权的数据子集。 |
| `GET/POST /projects` | GET 支持 `q,status,page,page_size`，返回 `{id,title,description,color,creator,created_at,total,finished,status,version}`。POST `{title,description?,color?,label_config,prelabel?}`；`prelabel={enabled,model_id?,label_map?,expected_endpoint_revision?,trigger?,display_threshold?,auto_accept?,accept_threshold?}`。复用原生项目 serializer；同事务建项目、profile、可选 binding、policy、审计/outbox。开启时必须提供兼容模型，并将兼容检查响应的 `endpoint_revision` 原样作为 `expected_endpoint_revision` 提交；服务比较端点当前配置修订并按提交 XML 重验，检查后端点换版返回 `409 MODEL_REVISION_CHANGED`。普通版本失配 409、配置不兼容 422、无绑定或策略权限 403，全部回滚。201 响应 `{project:ProjectSummary,model_binding:null\|{model_id,config_digest,endpoint_revision,model_version},prelabel_policy}`，读详情 `GET /projects/{id}` 回同形。M1 未接真实模型时 UI 只允许关闭预标注，服务对开启回 409 `PRELABEL_UNAVAILABLE`，不写伪绑定。第 1 步基本信息+智能策略，第 2 步模板/配置预览与最终校验。新流程不预建粗糙草稿，最后提交才建；导入进入 DM 后进行。旧 draft 路径保留兼容。项目配置可继续用原生 `POST /api/projects/validate/` 验证 XML，项目名则走最终提交的 serializer 校验，不能仅靠前端。`enabled=false` 时新建请求不得携带绑定模型；如需先绑定后启用，在项目设置中分别控制。 |
| `POST /projects/{id}/workbench/start`；`POST /projects/{id}/purge-preview`；`POST /projects/{id}/purges` | workbench 传 `{view_id?,task_id?}`，验权并幂等设置 `started_at`，返回 `{project_id,started_at}`，任务导航仍走既有 DM/next。预览传 `{kind:tasks\|annotations\|predictions}`，回 `{counts,confirm_token,expires_at}`（绑定组织/用户/项目、类型、资源版本，短期不复用）；提交含 `confirm_token` 和确认项目名，返回 maintenance `Job`。原生 settings PATCH、缓存重置、视图重置、删除项目保留，但受权限和维护锁约束。 |
| `GET/POST /models`；`GET/PATCH/DELETE /models/{id}`；`POST /models/{id}/checks` | 列表 `q,adapter,status`；写入 `{name,endpoint,adapter,model_key,credential_ref?,enabled}`，明细 `{id,name,endpoint?,adapter,model_key,model_version,runtime,capabilities,health,checked_at,latency_ms,bound_project_count,version}`；端点仅管理角色可读，凭证引用仅写不回显。手工检查 202 返回 `check_id`；`GET /models/{id}/checks/{check_id}` 回状态和脱敏说明；周期检查复用同队列。已绑定不可删 `MODEL_BOUND`；可先禁用，新任务禁止，历史数据不删。健康对记录的连接配置版本生效，过期显示 stale。 |
| `POST /models/{id}/compatibility`；`GET/PUT /projects/{id}/model-binding`；`GET/PUT /projects/{id}/prelabel-policy` | 兼容检查传 `{project_id}` 或新建项目草稿 `{label_config}`，可附 `{label_map}`；回 `{compatible,capabilities,issues,config_revision,endpoint_revision,model_version,proposed_label_map}`。绑定传 `{model_id,label_map,expected_endpoint_revision}`、解绑传 `model_id:null`；同租户且用户同时有模型读/绑定与项目改权限，写时重验 label config、能力、健康、版本。Policy `{enabled,trigger:import_sync\|manual\|on_open,display_threshold,auto_accept,accept_threshold,version}`，显示阈值缺省建议 `0.35`（截图示例），`0≤display≤accept≤1`，自动采纳缺省关；关后保留配置、阻止所有新预标注任务，对已排队/运行任务按停用策略收敛（见 §6）。 |
| `POST /projects/{id}/prelabels/preview`；`POST /projects/{id}/prelabels`；`POST /projects/{id}/tasks/{task_id}/prelabels` | preview 传 `{scope,task_ids?,overwrite}`，`scope=unlabeled_without_prediction\|selected\|unlabeled\|all`；返回 `{total,unlabeled,unlabeled_without_prediction,selected,eligible,policy_version,model_version}`。提交重复范围并带 `policy_version`，服务端重算/冻结 ID；`selected` 只收明确 ID，跨项目、不存在、空选择均失败，不把前端保存的过滤条件直接转 SQL。单条含 `{reason:manual\|on_open}`，202 返回 `Job`；先到先复用当前请求，编辑器不等待推理即可进入。 |
| `GET /projects/{id}/delivery-formats`；`GET/POST /deliveries`；`GET/DELETE /deliveries/{id}`；`GET /deliveries/{id}/files/{kind}` | 格式响应 `{formats:[{key,includes_media,enabled,reason?}]}`。列表可按 `q,project_id,format,status`；创建 `{project_id,name,format,scope:{type:all\|selected,task_ids?},include_media}` 返回 `{delivery,job}` 202。详情 `{id,number,name,project_id,format,task_count,status,snapshot_status,captured_at?,package?,manifest?,job_id,created_at}`，文件元数据 `{size_bytes,checksum:{algorithm:"sha256",value},filename,download_path}`。`kind=package\|manifest`，每次重新鉴权后同源流式下载（代理私有文件或网关，禁止匿名与公共永久 URL）。终态才能 DELETE，逻辑下架+独立 GC；运行中的取消、失败的重试统一走 Job 动作。 |
| `GET /jobs`；`GET /jobs/{id}`；`POST /jobs/{id}/actions`；`POST /jobs/dismiss-terminal` | 列表 `kind,state,project_id,page`，默认只返回 `{prelabel,delivery}` 两类任务，显式 `kind=maintenance` 时仅授权的项目管理员可见，设置弹窗也可直接 `GET /jobs/{id}` 查看清理进度；模型健康工作不进入业务任务面板。查询 `state` 与响应共用 §6.1 枚举（可多值），UI「进行中」=`queued/running/pausing/canceling`，「已暂停」=`paused`，「已完成」=`succeeded`，终止/失败独立筛选；`Job={id,number,kind,project_id,title,state,progress:{total,processed,succeeded,failed,skipped,phase},created_at,updated_at,version,allowed_actions,result_ref?}`；`snapshot_status?` 仅交付返回，枚举见 §6.4；`result_ref` 为可信 `{type,id}`，客户端映射到站内 route。动作 `{action:pause\|resume\|cancel\|retry\|dismiss}`；dismiss 或清理已完成只为当前用户隐藏，保留审计和交付包；自动轮询仅在页面可见，面板展开/有活动时建议 3–5s、自适应退避；错误与部分失败可筛。 |
| `GET/POST /system/users`；`GET/PATCH/DELETE /system/users/{member_id}`；`GET/POST /system/roles`；`GET/PATCH/DELETE /system/roles/{id}`；`PUT /system/roles/{id}/permissions`；`GET/POST /system/menus`；`PATCH/DELETE /system/menus/{id}` | 用户表按 `q,enabled,role_id` ，管理本组织成员 `{email/display_name,enabled,role_ids}`；创建/邀请复用原生用户流程，不回显密码；删除是撤销组织成员而非删 User。角色 `{key,name,description,enabled,permission_codes,member_count,system}`，按 `q,enabled`；菜单按 `q,type`，支持目录/页面/按钮，`route_key`、`permission` 静态白名单，拒绝跨组织父级、成环、删除非空父节点或重复键；页面与按钮 ID 不动态导入组件、不允许写脚本/外链。权限树只提交有效权限 code，不依赖菜单节点是否可见。 |

**原生接口保留**：`/api/projects/`、`/api/tasks/{id}/`、`/api/tasks/{id}/annotations/`、`/api/drafts/{id}/`、`/api/predictions/`、`/api/dm/*`、原生项目存储、导入和导出。分页尽量保持现有 SDK 行为（有权限用户仍可调用）；不是建两套 Task 或 Annotation CRUD。只有单条/明确选中范围的旧操作在通过统一权限与维护约束后保留原响应。原生 `DELETE /api/projects/{id}/tasks/` 和 DM 针对全项目的 tasks/annotations/predictions 清空在定开强制模式明确停用：授权和对象校验后返回 `409 PURGE_CONFIRMATION_REQUIRED`（保留原生错误 envelope，报错码及替代 API 纳入 SDK 迁移说明），统一走 `purge-preview → purges`；不把旧 DELETE 悄悄改成无确认的 202。

## 5. 数据模型、统计与权限

### 5.1 数据模型（全部新增表用 `mzs_` 前缀；原生业务对象保留主键）

| 表 | 主要字段 / 约束 |
|---|---|
| `user_preferences`、`project_profile` | `user_id PK/FK,theme,locale`；`project_id PK/FK,started_at?,last_activity_at,version,maintenance_state?`。只在实际任务进入或首条有效标注兼容回填 `started_at`；创建/导入不等于开始。 |
| `org_role`、`role_permission`、`member_role`、`member_access`、`menu_node` | 角色/菜单唯一 `(org_id,key)`；角色权限唯一 `(role_id,code)`；分配唯一 `(org_member_id,role_id)` 且同 org；`member_access` 一对一成员、组织内启停；菜单有 `parent_id,type,route_key,permission,order,enabled,title_zh,title_en,version`，同 org 父链接。用组织级 `access_version`（`org_access`）失效前端与服务端缓存。 |
| `model_endpoint`、`project_model_binding`、`prelabel_policy` | `(org_id,name)` 唯一；只存 `credential_ref`，`endpoint_revision,adapter,model_key,observed_version,capabilities,health_status,health_checked_at`；绑定 `project_id UNIQUE,model_endpoint_id,label_map,config_digest,validated_endpoint_revision`，模型外键受保护；policy 按项目唯一，阈值检查；新建项目尚无 XML 时只可预选，不写可运行策略。 |
| `job`、`job_item`、`job_outbox`、`job_dismissal` | Job：`id,org_id,project_id?,actor_member_id?,kind,source,state,version,attempt,generation,deployment_epoch,total,processed,...,phase,lease_until,heartbeat_at,request_hash,idempotency_key,config_snapshot,result_ref,error_code`；索引 `(org_id,kind,state,updated_at,id)` 与 `(project_id,state)`；人工命令用独立 `idempotency_record` 表，唯一 `(org_id,actor_member_id,operation,key)`，保存请求摘要和受理结果引用，同事务写入；无 scope 不重放响应。自动事件使用确定键。Item 唯一 `(job_id,task_id)`，含 task_revision、item state、terminal_reason、产物引用；task 删除后保留不可点击的历史 ID。Outbox 唯一 `(job_id,generation,partition_key)` 并按 `(dispatch_status,next_attempt_at)` 索引；Dismissal 唯一 `(user_id,job_id)`。 |
| `prelabel_output` | `(project_id,task_id,binding_id,model_version,config_digest,input_revision)` 标识当前定开预测，关联原生 `Prediction`；自动采纳登记来源及 `annotation_id`，任务级并发锁结合唯一键去重；存 `job_item_id,mapping_version,score` 用于溯源。历史预测若已被任何 Annotation 引用，不物理覆盖/改历史，用新 Prediction 和当前指针；旧 ML backend 删除可级联其所属 Prediction，因此新域不把自己输出挂到该 `model` 外键。 |
| `delivery`、`delivery_file`、`audit_event` | Delivery 含 `org_id,project_id,job_id,name,format,task_count,selection,dataset_snapshot_ref?,created_by,deleted_at`；产物 `(delivery_id,kind,attempt)` 唯一，`storage_key,size_bytes,sha256,filename,content_type,expires_at`；仅当前成功 attempt 可下载。Audit 记录 `org,actor,capability,target,action,result,request_id,created_at`，追加式及最小字段，不记录敏感素材、签名 URL、密钥。 |

项目/成员/任务引用均在业务层校验同组织；异步写入再次检查。审计/任务记录不能因项目软删消失，列表和深链接保留安全元数据或隐藏；跨租户不泄漏计数、错误或对象存在性。首发依赖应用层查询隔离与测试，不把 PostgreSQL RLS 当已实现；如客户有 RLS 合规硬要求，需要单独加入连接上下文与 worker 复检方案。

### 5.2 指标口径（与列表及工作台同源）

- `finished` 使用当前原生 `Task.is_labeled` 口径（包含原生 overlap/跳过策略影响），`total` 是可见、已提交项目的现存任务数，`completion_rate=finished/total`，不把只存预测当完成。项目展示状态：`total>0 && finished==total` → `completed`；否则存在工作台开始记录或有效标注活动 → `in_progress`；其余 `pending`。保留本版 FSM、不要映射或改写其状态。工作台快速筛选按 `is_labeled`，如果客户要求「有人标过一次」则必须在同一口径评审中显式拆出 `has_annotations`。
- 最近活跃=从组织配置时区计算的最近 14 个自然日内发生创建、上传/导入、标注或显式开始；最近项目按当前活动时间排序。14 日趋势用现存 Task 的 `created_at` 按日分组（不含已删除任务；若要历史不受删除影响，另做事件日聚合，不能称同一指标）。未指定时区以 UTC 配置运行，现场配置组织时区。
- 存储首发只统计授权项目内**平台托管上传和已发布交付对象**，不扫远端桶，不把外链按 0 算。文件表/上传记录关联受控存储的异步 `size_bytes` 盘点，按存储对象键去重，删除和失败清理入账；回 `{coverage:managed_only|partial|unavailable,as_of}`，UI 显示口径和未知状态。量大后按组织+可见范围缓存/预聚合，不跨权限缓存，不在请求中 `HEAD` 每个文件。

### 5.3 鉴权执行面：角色不等于可见数据，菜单更不是授权

- 复用 `users.User`、Django Session/CSRF 和现有 API token/JWT 策略（`label_studio/core/settings/base.py:300–312`、`label_studio/jwt_auth/`）；运行时取有效用户 + 当前组织有效成员（未撤销、未停用）+ action code + 项目/对象关系。首发默认是**同组织有 `projects.view` 可见**，标注员仅写自己标注，经理可管理组织内项目/任务/标注，组织管理员管用户/角色/菜单。没有 `ProjectGrant` 即不宣传「只看分配项目/任务」；若客户要求，应在 **W0 冻结合同前**确定范围并将 grant 带入所有查询和下载，不用 UI 隐藏替代。隔离范围未决定时可先做无授权副作用的 mock、文档和 I1 fixture；不能冻结真实权限合同。未分配角色无权限，管理员内置角色不得删除/停用；事务锁组织记录防止停用/撤销最后有效管理员，审计操作人及前后差异；故障恢复经宿主管理命令，审计，不开放匿名接口。
- `core/api_permissions.py` 的 DRF gate、`core/permissions.py` 的 rules 映射以及统一 `visible_projects(user)`/`authorize(user,capability,obj)` 共用策略；旧 view 的 `permission_required` 并非天然覆盖所有方法/动作。逐条登记 `route+method+domain action`，交付 W0 的端点/权限矩阵兼作回归用例；迁移期间先记录映射差异再强制；上线后受保护路由未登记默认拒绝，公开登录/健康等显式 allowlist。对象级校验之外，先在列表/计数过滤、再查详情；跨组织生产路径统一拒绝，自定义菜单、前端路由直达、cookie、SDK/token 不改变判断。组织范围来源必须来自认证上下文，不信请求 `org_id`。对 JWT `embed_project_id`（`label_studio/jwt_auth/middleware.py:73–77`）显式与授权范围取交集；此类令牌只能访问白名单中的绑定项目读/标注入口，不能使用组织级设置、模型管理或跨项目交付。Job 保存请求的能力上限，不随执行身份放宽。
- 最小权限矩阵：`dashboard.view`；`projects.view/create/change/delete/purge`；`tasks.view/create/change/delete/bulk_delete`；`annotations.view/create/change/delete`；`predictions.view/manage`；`prelabel.run/manage/auto_accept`；`models.view/manage/bind`；`deliveries.view/create/download/manage`；`jobs.view` 加对应域控制权限；`storages.manage` 映射原生 view/change/sync；`system.users.manage`、`system.roles.manage`、`system.menus.manage`。管理员默认全部；经理默认项目/数据/模型读与绑定、手动预标和交付（不授系统角色管理、全量项目清理、模型接入、自动采纳）；标注员默认首页、项目/任务/预测只读、本人标注 view/create/change、无交付/管理。批量动作在 action 层绑定权限组合（如预测变标注须 `annotations.create`，不能只有 `tasks.change`；选中批删需 `tasks.bulk_delete`，由管理员按需授予）。旧 `/next/` 及任一带预测/锁副作用的读取需额外检查对应动作权限；无执行权限时查询只能返回纯读数据，不能借 GET 调用推理。托管源文件与已认证下载检查项目和资源的真实关系，不以可访问路径作为授权。角色树用稳定 code 和展示层级，权限码不可由动态菜单创建；强制安全相关 UI 的权限由服务返回，已打开页面在权限变化后刷新、请求直接被服务拒绝。
- **必覆盖的旧入口**：项目列表/详情/next/settings，DM actions（`label_studio/data_manager/api.py:873–906`）和 views、原生任务/标注/草稿/预测、批量导入重导与完成回调、云存储同步、ML backend/直接预测、exports/conversions/download、上传附件和 local-files 媒体访问、用户成员/invites、webhook 管理、Django admin、RQ 管理。保留 admin 为限运维入口，不承担业务管理员权限。少用只靠过期缓存；业务下载使用授权代理以保持撤权，推理素材引用短时最小范围，已流出的媒体无法事后收回。用户触发 Job 在每次认领/提交边界复验当前权限；系统触发在服务身份下限定项目，并重验策略、组织和绑定，不能借前人权限。

### 5.4 项目及编辑器行为

- 设置弹窗复用常规/标注配置/标注界面/智能预标/危险区，保留原生存储等设置的二级入口；`web/apps/labelstudio/src/pages/Settings/index.jsx:12,41` 当前是独立设置路由，`providers/ProjectProvider.tsx:33,47–56` 默认按 URL 取项目，列表弹窗需显式注入 `project_id`；五类标签页与旧深链都应复用同一个表单实现。暂未保存的设置离开需要确认。已保存的 label config 改动造成不兼容时，在同事务暂停定开绑定运行资格并提示重新验证，旧预测/标注不被重写。常规颜色、顺序/均匀采样使用原生字段。
- 危险清理只预览、确认后排队；任务清理会删任务及其附属标注/预测/草稿并清计数，保留项目模板、存储配置及源对象；标注清理保留预测、但更新 overlap 与摘要；预测清理不得删除正式标注：`label_studio/tasks/models.py:782–788` 是 `SET_NULL`，在断开前将必要来源信息保存在标注快照或定开审计，不能让只靠 `parent_prediction` 的机器来源消失。不删外部云源文件；平台上传孤儿 GC 是独立保留策略。维护锁与导入、写标注、快照和预标注互斥，采用下述共享协议；发现活动任务返回 409 或等待到检查点；清理分批事务、可核对重复执行、最终重算同步校验；不承诺 UI 一键恢复，生产按预先测试过的备份恢复，若有正在交付的快照按其状态挡清理。
- 边界协议：所有写入和快照准入遵循固定顺序 `组织权限版本（共享）→ 项目维护门闩（共享）→ Task 行（按 ID 递增独占）→ Job/Item（必要时）`。组织撤权改用权限版本独占锁；项目清理先独占项目门闩并持久化 `maintenance_state`，拒绝新写/新快照，然后收敛活动快照、导入及预测分片，最后以该维护身份逐片执行；禁止拿大锁做远程 I/O。旧 `/next/` 的 `Task.set_lock`（`label_studio/projects/functions/next_task.py:578–580`、`label_studio/tasks/models.py:420–445`）、指定任务显式进入/占编辑权、草稿、人工提交、原生导入/DM 批量动作与 AI 提交均经过共享服务。准入检查和 `TaskLock` 写入在同一 task 事务，不让 AI 在人工已取得编辑权之后抢先采纳。控制 API 只在同一 Job 写事务确认状态和版本，不持 Job 锁反向请求项目或任务锁。PostgreSQL 并发测试显式交错 `next/进入/存草稿 ↔ 自动采纳`、`维护开始 ↔ 原生写入/快照` 和 `撤权/取消 ↔ 成品发布`；没有该覆盖，不开放自动采纳和破坏性清理。

- 专注态沿用单实例 `DataManager → LSFWrapper → LabelStudio`；URL/返回位置保留 `view,filter,sort,task`，点击行只显式进入；开始沿用采样 next，指定任务/上一条下一条按当前列表范围。准备数据可预取只读 payload，**不能**预取会占锁/计算预测的 GET 或对所有相邻任务触发推理。切换序号保护过期请求，保存/放弃/留在当前页三选，草稿同步、编辑历史和任务锁按原生命周期；新控件复用 `sdk/lsf-sdk.js:389–498,1097–1160,1373–1379` 的编辑器装载/草稿机制，但**必须等待成功才切任务**。现有 `components/MainView/DataView/Table.jsx:199–209` 行点击未等 `saveDraft()`；`sdk/dm-sdk.js:565–605` 的 teardown 可能在失败后继续，不能照搬为正常退出行为。删除当前项之后找可见下一条，无任务回到列表。AI 更新仅刷新当前任务的预测栏，不重建编辑器、不覆盖编辑中的区域；多模态冒烟含图像、文本、音频、视频、时序（HTML 与图片浮层至少覆盖主题回归）。

## 6. 异步任务、预标注、推理与交付细则

### 6.1 状态机与调度

- **受理**：同一 PG 事务写 Job、范围/快照描述、首个 Outbox、审计；批量物化使用集合写入和配额，拒绝超上限。Dispatcher 用短事务 `SKIP LOCKED` 认领到期 Outbox，出事务投递，按确定键记录；若在成功入队与确认之间崩溃，允许重发，worker 用 DB CAS + generation + item 唯一键挡重复。Broker 消息丢失/Redis 重启后，调度器根据 PG 的超时派发记录和 lease 重新投递；Redis/RQ UI 不作为业务对账基准。
- **执行**：`queued → running → succeeded | partial_failed | failed`；预标注可 `queued → paused`，运行时 `running → pausing → paused → queued`；取消 `queued/paused → canceled`，运行或暂停中的 `→ canceling → canceled`。`failed/partial_failed/canceled → queued` 仅在对应域允许、权限与版本复核通过、且符合各域的重试规则时开启新 attempt；交付的三种快照状态见 §6.4。`succeeded` 不重试。交付/维护不提供暂停/继续；维护一旦进入不可逆清理阶段，不给用户取消，只能恢复未完成分片。重试/恢复增长 generation；worker 有租约/心跳，在最终写入或发布时再次核对租约、generation、状态、资源与权限，过期 worker 不提交。连接/超时/临时 5xx 有限指数退避；永久验证/不兼容不自动重试。取消不回滚已提交预测/标注；不给过期交付产物下载。`processed=succeeded+failed+skipped`；取消剩余计入单独终止原因，未执行工作不可显示成功 100%。交付有阶段 `snapshot/convert/package/publish`，未发布时百分比允许不确定，只有成功才显示 100%。
- **规模与隔离**：手动/定时事件只投可见、符合策略的项目，按 org/project/模型限并发及频率，交互独立池、防止长期阻塞；超限 429 或明确等待。M0 用环境配置上限（测试环境可先设单批最大 10,000 个 ID、推理批最大 16、每项目一个批量任务；不是性能承诺），交付包大小、暂存配额、保留期随客户容量样本确认。观测 `oldest_queued_age`、运行数、预测时延/错误率、worker 心跳、Outbox 重投数、产物失败率与磁盘水位；串联 request/job/item ID，不记录源内容。

### 6.2 三种预标注触发与写入约束

1. **手动**：DM 批量计划预览与执行，单条 AI 是显式入口；开关为开且权限 `prelabel.run`。若选择全量含已标，也只刷新预测层，正式标注不删、不改。`overwrite=false` 保留当前兼容模型的已有预测；`true` 仅替换该定开模型当前预测指针，不影响其他模型、上传预测或历史引用。默认 scope 的「无预测」按任务上没有有效可展示预测判断，不只看本次模型；状态或预测变化导致在 worker 检查时不再入选，记 skipped。
2. **导入/同步**：同步/异步导入、重导入、存储批量/逐条新建分支，在创建真实 Task 的成功事务写唯一来源事件/Outbox；不对 `commit_to_project=false`、预上传或同步已存在任务触发，不依赖可重试的外部 Webhook。证据：`label_studio/data_import/api.py:283,293,719`、`data_import/functions.py:286,460`、`io_storages/base_models.py:583–591,765–882`；批量绕过 `Task.save`，单独 `post_save` 信号不够。若导入分多事务，事件按已提交任务分片和同一 source batch 去重；批次结束汇总，不能假设整批一个事务。
3. **打开任务**：只在编辑器显式加载当前任务时请求优先队列、允许先进入后刷新预测；仅同一个输入版本合并在途请求。老代码 `label_studio/tasks/api.py:415,454–459` 和 `data_manager/api.py:600` 有既有自动预测；定开绑定启用时在传统自动入口协调为单一执行者，避免 GET 与新 Job 双推理。旧项目不启用定开时保留 legacy 行为；导入不依赖默认的「第一个 ML 后端」。
4. **置信与竞态**：worker 检查策略有效版本、绑定、实验配置、输入资源版本、授权后推理；`display_threshold` 过滤展示/结果入库的 region 或 task score，插件明确声明 score 口径；无分数不自动采纳且作不可比较提示，未知 label/不完整输出不得自动采纳。阈值采纳使用模型声明的 task score 或取必需 region 分数最小值；必须生成完整可提交标注且 `score≥accept_threshold`，仅对当前无非取消正式标注、无活跃人工锁/草稿的数据生效，采用原生 `bulk_create_annotations_with_side_effects`，记录专用服务身份与 `parent_prediction_id`、模型版本/映射版本。人工取得编辑权/提交、旧 DM prediction-to-annotation、自动采纳按 §5.4 同一锁协议复查，最终写入事务复核维护状态、配置版本及 worker generation；推理期间不持行锁。人工已经开始/写入时智能仅留预测；如果自动标注先提交，人工仍能按权限复核/修改，不得把 AI 伪装成人工。关闭策略或撤销绑定后，未提交工作在下一检查点停止；历史正式成果不回退；普通策略修改前后 Job 不混跑，版本不符转可解释终态，重试须新建运行或确认重新取配置。

### 6.3 独立推理服务接口与兼容性

- 服务接口：`GET /health/live` 进程检查，`GET /health/ready`（就绪才接流量）；`GET /v1/version` 回 `{service_version,protocol_version,adapter,model_key,model_version,runtime:{provider,device,arch},capabilities}`；固定项目权限与模型能力由平台编译，服务只按 schema 生成与映射结果，不拥有/修改数据。`POST /v1/predict` 请求 `{request_id,model_key,model_version,mode:batch|interactive,label_schema,items:[{task_id,inputs,context?}],mapping_version,label_map}`。`label_schema` 为 `{config_digest,output_controls:[{from_name,to_name,type,labels}]}`。`inputs` 是受控媒体引用/有大小限制的内联数据；response `{request_id,model_version,mapping_version,items:[{task_id,status,result[],score?,error_code?,warnings?}],timings_ms}`，`result[]` 使用现有 LS Tag 结构 (`from_name/to_name/type/value`，保留几何/尺寸等各类型必需字段)；`status=ok|no_result|error`，批量允许逐条错误，HTTP 5xx 表示请求级暂态失败。上游也校验 task ID 对齐、不允许多出结果与不支持标签，超时及体积双向限制。平台和推理之间服务凭证/TLS，健康探针只在内网，版本实际设备可见；设专用模型端点/媒体出站允许列表、请求校验、禁止非必要重定向与跨主机传凭证，内网模型走批准的固定服务名，不照抄截图的 `127.0.0.1` 部署地址。
- 适配器 `native_v1` 与 `ls_ml`：原生服务遵循上述统一契约；现有 LS 风格服务用 `/health`、`/setup`、`/predict`、`/versions` 做兼容（缺少版本接口时以已验证的 setup/health 或受管版本为依据，标能力缺失），分别探测 `interactive/batch` 支持。禁用旧服务默认动态外连，只允许经审计的注册目标；健康检查失败、版本/能力改变后，旧绑定标 stale 并复检，不能悄悄更换版本。CPU 无需 GPU，默认使用 ONNX Runtime CPU；可选 CUDA 单独镜像；国产化通过 runtime adapter 与独立镜像/依赖锁定，能在支持的目标 OS/架构上用 CPU fallback 时需显式报告实际 runtime，不冒称已支持国产 NPU/芯片。模型权重固定版本和许可；离线部署提供镜像、依赖和权重自带包，禁止启动时私自拉取公网。
- 能力判断基于 `label_config` 解析的 **输入模态 + 控件类型 + 绑定对象 + 标签集合 + 交互模式**，例如 `Image/RectangleLabels` 对检测，`Image/PolygonLabels` 对分割，`Image/Choices` 对分类；不是用项目名推断类型，也不承诺一个检测 checkpoint 天生能做三类。中英映射优先项目显式映射，其次厂商受控双语别名表和归一化精确匹配；歧义/未知列出并拒绝自动采纳，不自由翻译、也不变更存量 XML `value`。**可开工验收样例**：CPU 图像框端到端优先，分类/分割各自用匹配权重验收；文本、音视频和时序继续人工，只有签约模型/能力清单确认后才宣称支持相应 AI。ASR 清单是交付格式，不等于首发承诺 ASR 推理。

### 6.4 数据集交付：快照、格式与清单

- 一次提交绑定一个项目，创建时冻结 ID 范围；第一个成功的快照阶段由 worker 用单个**有时限的 PostgreSQL `REPEATABLE READ` 只读事务**分批流式读取任务、标注、XML 和素材引用元数据，固定读视图并记录 `captured_at`（提交至开工间可能变化，详情标记）。事务期间只写本地受限 spool，不调用外部存储；事务结束后将固定清单与原始标注快照发布为不可变暂存。随后按清单锁定对象版本/源内容摘要复制媒体，不能校验一致性或对象缺失时返回 `SOURCE_CHANGED`，不可静默输出缩水包。进度的 `snapshot_status` 为 `not_captured/available/expired`：首捕暂态失败且仍 `not_captured` 时 `retry` 重读并显示新的 `captured_at`；`available` 的失败/取消从原快照重试；`expired` 回 409 `SNAPSHOT_EXPIRED`、不返回 `retry`，提示有权限者新建；确定性 `SOURCE_CHANGED` 则提示核对来源并新建。详情回 `snapshot_status,captured_at?`。验收首捕失败/重抓、capture 内并发修改仍读同版本、媒体变更或过期拒绝重试；不把完整素材装进 PG/RQ。复用原生 `ExportMixin` 的 serialization/业务过滤和 SDK converter，转换使用冻结 XML，而不是原 `convert_file` 现读项目配置；避免使用其二次排默认队列或原生 `Export` 状态作为新 Job 状态。
- 格式发现来自原生 converter，首发用客户样本验收 `JSON`、`CSV`、`YOLO`、`YOLO_WITH_IMAGES`、`ASR_MANIFEST`；`ASR_MANIFEST` 的资源包含/布局以客户样本确认，不以截图的行数或大小为规范。`all` 默认发布已完成/有有效标注的数据，不把无标记录或预测误作正式训练标签；明确选中含不可交付项时返回校验信息。区分只导标签和携带素材；转换不支持的模板返回 422，不偷偷降级为 JSON。
- 清单 UTF-8 JSON：`schema_version,delivery_id,project_id,format,captured_at,config_digest,task_count,package:{filename,size_bytes,sha256},files:[{relative_path,content_type,size_bytes,sha256}]`，清单单独下载，不把其自身哈希递归写入。使用标准库 SHA-256 计算最终实际发布字节并抽验，不复用原生 MD5 作为新契约。暂存 key 含 attempt；最终 PG 事务在完整上传、校验、授权和版本核对之后原子切换到该次产物索引，临时或废弃文件由幂等 GC 回收。包文件名安全规范化、限制打包大小及路径；删除先撤下载权限再排清理，清空任务中心不触及文件；未成功或已撤/过期均不能下载。

## 7. 可并行工作包与交付门槛

`新增`表示拟接入路径；没有列出的模块不必迁移。每包提交可独测的接口/页面/运维证据，再做同环境验收。**默认实际排期**：鸡你太美先 `W0 → O1 基础环境 → B1 → B3 → B2 → I1 CPU/B4 → B5 → O1 演练`；按需先用 I1 fixture 给 B4。若增加独立后端，可把 I1 和 B5 交给不同开发人与 B4 并行，但共享入口不并行改。鸡你太美是授权 gate、原生写入挂钩、Job 状态机和 Django 迁移序列的合并责任人；B1 先收口旧入口和项目/任务共享 gate，B2/B4 只向该 gate 增挂钩，B3 维护 Job 公共状态，禁止 B4/B5 各自扩展状态机；迁移按 B1→B3→B2→B4→B5 落主线并校验依赖。**并行从 W0 开始**：妹妹按 mock 做 F1/F2/F3 的可见路径，芝浦独立推进 D1；未冻项目隔离范围不发布真实鉴权合同。

| 包 / 负责人 / 阶段 | 路径与范围 | 依赖 | 可验收结果 |
|---|---|---|---|
| **W0 合同基线 — 鸡你太美 + 妹妹；芝浦归档 · M0** | 新 `docs/maizhishu/contracts/`：§4 的 OpenAPI、Job 状态/错误字典、16 张截图场景编号、统一权限码；`web/apps/labelstudio-e2e/` 从固定 fixture 起步 | 无 | mock 可跑，项目、模型、Job、交付和用户菜单四态联通；QA 能用同 fixture 核对统计分母、筛选、按钮权限。 |
| **B1 权限底座 — 鸡你太美 · M0/M1** | 新 `label_studio/mzs/access/`、迁移、审计；改 `core/api_permissions.py`、`core/permissions.py` 以及 `projects/`、`tasks/`、`data_manager/`、`organizations/` 等旧路由授权与权限测试 | W0；B1→B3→B2 是默认人力安排；增配独立后端时可并行实现非共享部分，上线仍依赖 B1 | 组织管理员/经理/标注员/无角色四类测试，Session/Token/JWT/不同组织与 scope 组合、老动作/导出/媒体入口全覆盖；禁止撤销最后管理员；有权限的旧 API 保持兼容，原生整项目清除是明确例外，必须 `409 PURGE_CONFIRMATION_REQUIRED`；不允许绕过二次确认。 |
| **B2 项目/概览 — 鸡你太美 · M1** | 新 `mzs/project_ops/`、`mzs/overview/`；改 `projects/api.py,serializers.py`、`data_import/`、`tasks/` 需要的统计/活动挂钩，维护 Job 与清理服务 | W0；对接 B1/B3；M1 只能保存关闭态；启用须 B4 的真实 binding 与 policy | 原子创建失败不留孤儿项目，进度/状态一致；14 日空桶、0/0、未知/部分存储、无权限统计和清理确认/重算通过；用存量项目样本复核。 |
| **B3 队列与任务总线 — 鸡你太美 · M0 起** | 新 `mzs/jobs/`（model、状态服务、Outbox、dispatcher、worker 入口、测试），接 `core/settings/`、`core/redis.py`，定开 Job 不依赖 HTTP 请求线程 | W0、O1 基础环境；以后接 B4/B5 | Redis 停机仍持久 queued、恢复无人工重提；worker kill、重复投递、过期租约/非法状态、用户撤权、dismiss 不删除域数据；后台任务部分失败可筛。 |
| **B4 模型仓库及预标注 — 鸡你太美 · M2** | 新 `mzs/model_registry/`、`mzs/prelabel/`；接 `ml/api_connector.py` 兼容层、`data_import/{api,functions}.py`、`io_storages/base_models.py`、`tasks/{api,functions}.py`、DM legacy predict/actions | W0；联调 B1/B3/I1，先用 stub | 三触发和四批量范围，确认不可给跨项目/不兼容/禁用模型绑定；并发和重试同版本不重复写，人工优先，取消停在边界，兼容原预测内容和旧项目。 |
| **I1 独立推理 — 鸡你太美 / 推理工程 · M2** | 新 `services/mzs-inference/`（服务、协议测试、CPU/CUDA/厂商构建 profiles、模型清单）；`deploy/mzs/` 配置对接 O1 | W0；CPU 与 B4 可独立对接 mock；国产矩阵待客户 | 独立起停且不连业务 DB；固定 CPU 样本（框、分类、分割分别用对应权重）输出可被 LS 消费；授权/超时/无结果/未知标签/非法素材可解释；设备实际值、性能/精度对照、CUDA 及承诺的国产环境用客户设备实测签收。 |
| **B5 数据集交付 — 鸡你太美 · M3** | 新 `mzs/delivery/` 及快照/产物测试，复用 `data_export/{mixins,serializers}.py` 与 SDK converter，私有存储适配 | W0+B3+O1 基础环境；默认 B4 后做，增配独立后端才与 B4 并行；联调 B1 | 两项目各一份、5 种兼容格式按真实模板筛可用性；产物与清单 SHA-256/字节匹配；停机、取消、重试、撤权/软删期间不可下错文件。 |
| **F1 全局壳、首页和系统页 — 妹妹 · M1** | 改 `web/apps/labelstudio/src/{app,providers,components/Menubar,components/Breadcrumbs,pages/Home,config}`；新增 `pages/System/`；接 `web/libs/ui/src/tokens/`、`app-common`、登录 Django 模板 | W0 先 mock；联调 B1/B2 | 对照 01、10–13、16；主题/中英重载不闪回、键盘焦点/面包屑/窄屏/无权限/空态和失败态可走；未分配角色无受保护路由。 |
| **F2 项目和标注工作台 — 妹妹 · M1/M2** | 改 `web/apps/labelstudio/src/pages/{Projects,CreateProject,Settings,DataManager}/`，`web/libs/datamanager/src/{sdk,stores,components}/`；editor 仅面板/文案/快捷键体验，不重绘标注引擎 | W0 先 mock；B1/B2 人工；B4 接智能 | 对照 02、03、05–07、14、15；两步异常不丢输入，返回保留筛选，长序列下一条无串任务，未保存拦截，原生提交/草稿/撤销/标签快捷键/多模态无回归，AI 不重建编辑器。 |
| **F3 模型、交付、任务面板 — 妹妹 · M2/M3** | 改 `web/apps/labelstudio/src/pages/Organization/Models/ModelsPage.tsx`，新增 `pages/DeliveryCenter/`、`components/TaskCenter/`；API hooks 按域拆 | W0/F1 shell；B3/B4/B5 分批联调 | 对照 04、08、09；模型检查状态及兼容原因、项目绑定、包和清单两入口，动作严格跟随能力/状态，失败区分重试/重建；切换项目和角色无旧数据闪现。 |
| **O1 部署、安全、迁移演练 — 鸡你太美（工程） · M0 起/M3 签收** | 新 `deploy/mzs/`、`scripts/mzs/`（预检/部署/更新/扩容/HTTPS/巡检/备份恢复/回滚）；复用 `Dockerfile`、`deploy/` 原入口 | W0 后交付 PG/RQ/私有存储基础环境；全栈演练再接 I1/B3/B5，可与文档并行 | 从干净主机离线/内网安装、重复执行不破坏数据；DB/存储可恢复、HTTPS/证书换新、worker 加副本不重复、滚动升级与回滚演练有日志。 |
| **D1 文档与验收用例 — 芝浦 · M0 起/M3 签收** | 新 `docs/maizhishu/{user-guide,admin-guide,operations,acceptance}/`：中英文操作说明、角色矩阵、容量和格式/模型支持表、故障排查及脚本手册、样本及验证记录 | 仅 W0 即开工，先写带编号脚本与操作流程；按 M1–3 录实测 | 11 条逐一对应测试用例和验收截图；非开发人员能按本文档建项目、标注、跑 AI、下载验包与处理失败；运维可从演练文档复跑恢复，未签能力清楚标注。 |

## 8. 上线、回滚与客户待确认项

### 8.1 风险与取舍

| 风险 | 减缓 / 放行标准 |
|---|---|
| **旧路径漏授权、存量用户锁死** | 原生 DRF、非 DRF 下载/媒体、批量 action、worker、token scope 都纳入端点矩阵，拒绝测试覆盖「只隐藏菜单仍能调用」一类误配。上线前先完成成员盘点、管理员映射 dry-run、双账号验证和只读审计试跑；未分派角色不自动赋管理员。切权限不靠降级回 `is_authenticated`。 |
| **现有 Redis 关闭、SQLite/GIL/单机卷不适合强异步/横向扩容** | 生产定开使用 PostgreSQL。Redis 只丢执行信号不丢业务状态；普通 RQ 现有队列按负载开 worker。SQLite 存量必须另开停写迁移窗口，通过实际大小/外键/序列/文件校验与重演才作承诺，严禁在旧库就地切换数据库或让多容器各写本地目录。 |
| **自动采纳、项目状态或导出定义误读** | 初始关闭自动采纳，UI 区分预测/机器采纳/人工结果；边界重复提交/并发回归。提供固定样本对比标签数、`is_labeled`、状态与趋势；客户要求 0/7 进行中已能用显式开始满足，不据示例推导任意隐藏状态。 |
| **媒体 URL、运行时、版本或时延不可控** | 仅允许审批的接入目标及私有数据面；组件 degrade，人工不受推理不可用影响。模型版本固定，CPU 与 GPU 结果做格式/容差对比，国产化以实际 CPU/加速卡、OS、驱动、算子实测确认，不许把「能起容器」当性能已签。 |
| **大包/大项目交付冲击 DB、临时盘或对象存储** | 按项目/组织限并发和容量，快照和转换分阶段、时间/空间上限、撤权复检。下载查私有工件权限；旧端点仍需限额，不能仅保护新交付。首发未知峰值用基准场景验收、客户签最大量/保留期后配置。 |
| **生产启停与脚本误伤** | 示例 Compose 带 `trust` 与 `latest`，生产另设锁定镜像 tag/digest、最小权限用户/网络、可信代理与 CSRF/Host 配置、TLS、私有存储、Redis 认证、按范围监控。备份默认不删旧数据，回滚脚本默认不逆迁移。离线包扫描依赖、镜像、权重许可，脚本不下载并执行未验证代码。 |

### 8.2 部署与迁移顺序

1. **预检 / 快照**：脚本 `preflight` 检环境、磁盘、时间同步、目标硬件、镜像摘要、证书与网络；检测旧版本、DB 类型/容量、特性开关、文件属主、管理员候选、活跃导入与 Job。不在命令行/日志回显密钥。`backup` 同步或用清晰一致性截点备份 PG、源文件/对象映射、定开产物与安全配置，并实际在隔离环境 `restore` 核对。Redis 备份不是恢复业务真相的必要条件。
2. **扩展式迁移**：新增表、可空字段/线上安全索引，脚本 `migrate` 只允许一个实例执行，复用 `deploy/docker-entrypoint.sh` 的 `label-studio-migrate` 专用入口；app replica 用生产配置跳过迁移，不能仅依赖锁避免重复跑。保留旧主键、旧 API、现有模型连接、导出与标注，预标缺省关闭，模型不自动导入凭证。分批可续 backfill 活跃/开始时间、组织角色种子与尺寸盘点，报告差异（旧项目可从已有有效标注推起始近似值，记录来源）。存量角色默认显示建议映射与影响清单，管理员确认后一次性启用。初始化无映射普通成员不上管理权限；保留受审计的紧急入口。对 PostgreSQL 快照演练失败回滚、再次执行、各类旧 API 和媒体样本。
3. **发布 / 扩容**：`deploy` 健康就绪顺序 PG→Redis→共享存储→应用与对应 queues/worker→有需要的推理服务→HTTPS 入口。启用权限前完成新旧版本兼容演练：扩表与写兼容通过 → 角色/成员有效性逐项对账、两种有效管理员方式验证 → 静默 canary 比对新旧授权决策，未映射有清单 → 收敛并隔离旧 Web/worker 和对象访问、写入权限版本切点 → 全流量仅进新授权实例 → smoke 验证允许和拒绝后开放。每步失败停在前一安全状态；未通过时不开放强制后的流量。`upgrade` 先收敛新任务、验证新旧 worker 的 payload 兼容窗口、canary 健康再切流；`scale` 只增 stateless app/worker 或调整配额，不按应用副本数顺手复制 PG/Redis；共享用户上传/交付存储，CPU/GPU worker/predict 服务单独限并发，证书配置检查后热 reload。单机故障域不承诺 HA，跨机需独立持久服务和容量验收。
4. **回滚 / 巡检**：`inspect` 给机器可读输出与非零退出码，检查备份可读、TLS 期限、worker/queue lag、外推理可用、磁盘水位、应用日志和权限冒烟。`rollback` 默认切回**已确认兼容的**应用镜像、保持扩展 schema，冻结新任务、保留产物；权限已强制时，不得切换到没有等价授权的旧构建；M3 前指定并实测带同等授权/数据范围、维护门闩和清理确认语义的回退镜像。镜像需通过 `DELETE /api/projects/{id}/tasks/` 与 DM 全项目清空均返回 `409 PURGE_CONFIRMATION_REQUIRED` 的回归。若没有通过该门槛的镜像，则在网关**同时关闭所有受保护的读写入口、私有媒体/下载和后台消费者**，而不是只停写；直连应用/对象路径同时隔离，直到恢复同等授权。破坏性恢复须有单独审批、评估停写点后数据损失和重放，恢复同一致性截点的 PG、对象版本与 Outbox；先隔离旧 worker 和 Redis 队列，再以新的部署 epoch 恢复投递，旧 worker 无权发布。输出 RPO/RTO 实测。生产演练验证权限不松绑、清单可下且不新产生重复预测。

### 8.3 待客户确认（不阻止 W0 与人工主线设计开工）

1. **项目可见范围与存量角色**：默认同组织授权的项目可见、标注员只写自己的标注。如果需要「按项目或按任务分配隔离」，应在 **W0 冻结合同之前**确认；给出旧用户的管理员/经理/标注员映射及紧急联系人。
2. **自动采纳与交付口径**：是否允许 AI 正式计入完成率；默认关闭。是否需要交付包排除机器采纳、`ASR_MANIFEST` 是否必须包含音频文件；默认按项目可见合格有效标注导出，模板和格式须以样本签收。有单包聚合多个项目的需求须追加设计（模板同构、去重、权限变化、目录结构与项目归属）。
3. **环境与容量**：给出信创硬件/OS/驱动/芯片型号、隔离网络和 GPU/CPU 条件，交付格式样本、预计峰值/最大包/保留期与可接受推理时延、磁盘与 RPO/RTO。没有现场信息不承诺具体国产加速芯片及吞吐，在客户签收设备/OS/runtime 支持矩阵前不能宣称考核点 7 已交付；先用 CPU 参考配置跑通集成链路。

## 9. 最终验收证据清单

每项独立签收的最短证据如下，统一归档到 `docs/maizhishu/acceptance/`：

| 编号 | 主责 | 可复跑证据与放行条件 |
|---|---|---|
| 01 | 妹妹 | 亮/暗与中/英四组合录屏；账号、登录、DM、编辑器及快捷键实走。 |
| 02 | 妹妹 + 鸡你太美 | 固定样本数据的计数、14 日零值、未知存储和授权对账记录。 |
| 03 | 妹妹 + 鸡你太美 | 两步创建成功与无残留失败、状态/分页、清理确认与重算记录。 |
| 04 | 妹妹 | 五模态提交冒烟；编辑器快切、保存失败不离开、单删可见。 |
| 05 | 鸡你太美 + 妹妹 | 同组织绑定成功，失联、版本变化和不兼容模型均拒绝。 |
| 06 | 鸡你太美 + 妹妹 | 三触发/四范围、并发、高置信自动转正式标注的隔离环境实证，包括来源和完成口径；生产默认关不等于跳过验收。 |
| 07 | 鸡你太美 + 客户环境负责人 | CPU 无 GPU、CUDA、商定信创环境分别实跑；保存硬件/OS/运行时和准确率/时延的客户签收矩阵，不能用 CPU 演示替代全项。 |
| 08 | 鸡你太美 + 妹妹 | 客户模板的包与清单抽验、失败/取消/重试、过期/撤权不能下。 |
| 09 | 妹妹 + 鸡你太美 | 两类 Job 的刷新、合法动作和结果跳转；仅清面板不影响文件。 |
| 10 | 鸡你太美 + 妹妹 | 角色×入口的允许/拒绝样本，包含旧 SDK、媒体、数据管理动作与最后管理员保护。 |
| 11 | 鸡你太美（工程）+ 芝浦 | 客户部署环境操作记录；部署/更新/扩容/TLS/巡检/备份恢复与安全回滚全跑，保留 RPO/RTO。 |

- **人工回归**：中英深浅两乘二；从首页新建项目、配置模板、上传、过滤和打开现有五类多模态，提交/草稿、回列表、权限矩阵、危险清理后的摘要/计数与原有 Webhook。
- **AI**：一组兼容/不兼容配置、一组双语且有歧义样本、三种触发、四种批量范围、并发人工/AI、预测覆盖/取消/恢复、每种模型 score 缺失与版本漂移路径；CPU 断服务不挡人工，硬件目标使用实物留存日志。
- **交付与运维**：旧格式兼容及 5 格式样本；校验实际文件字节、清单排序与无越权下载；故障注入验证 Redis 中断、worker 重启、陈旧租约、产物过期和恢复；老库迁移、新库部署、TLS、扩容和回滚各一次并留签收记录。
- **交接约束**：本报告是设计成果，不是已实现或实机通过的功能。部署、性能、真实介质、客户授权矩阵等待实现后的验收证据；不能把本次静态查证写成测试通过。
