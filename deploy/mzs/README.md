# O1 单机基础环境

`compose.yml` 使用现有 Label Studio 镜像的 uWSGI、Nginx 和锁定迁移入口。Nginx 回环端口承接主机上的 HTTPS 代理，并由镜像提供静态文件。站点代理需覆盖客户端提供的 `X-Forwarded-Proto` 为 `https`、校验预期 `Host`，并保留正确的站点 Host。现场代理、证书与续签纳入后续演练。

## 配置与预检

1. 从 `compose.env.example` 拷贝一份外部配置。填入已审查并预载入的应用、官方 PostgreSQL 16、官方 Redis 7 镜像摘要，以及站点域名。示例摘要只用来渲染配置。PostgreSQL 16 的数据目录挂载为 `/var/lib/postgresql/data`。
2. 在代码目录外准备私有宿主机目录及独立秘密目录。`MZS_PRIVATE_STORAGE_DIR` 应可由应用容器 UID 1001 读写，且不在 HTTP 静态路径下。应用与 worker 共享这个目录和原生 `uploads` 卷。`MZS_PRIVATE_STORAGE_ROOT` 是 B5 待接入的路径约定。已有上传仍走原生路径，生产媒体的对象级授权由 B1 接入。
3. 在 `MZS_SECRETS_DIR` 下配备四个独立的单行文件 `db_bootstrap_password`、`db_app_password`、`redis_password`、`django_secret_key`，每个至少 64 个随机小写十六进制字符。限制宿主目录的遍历权限，在目标 Docker 实现下核对每个容器的运行用户可读其挂载的秘密。普通 Compose 文件型 secrets 是绑定挂载，容器内可读性受宿主权限影响。脚本只验证文件存在和内容形态。PG 初始化脚本只在空数据卷执行，为应用创建专用非超级用户和数据库。
4. 运行 `scripts/mzs/ops config deploy/mzs/compose.env.example` 做纯静态检查。替换现场路径后，用 `scripts/mzs/ops preflight <环境文件>` 额外检查目录和秘密文件。现场另核对 UID/GID、镜像架构与摘要、磁盘余量、证书、时间同步、入站防火墙和出站白名单。

独立推理接入时先使用 ONNX Runtime CPU，GPU 与国产化适配按客户提供的硬件清单实测。接口与权限契约见 [docs/maizhishu/contracts/README.md](../../docs/maizhishu/contracts/README.md)，运维操作见 [scripts/mzs/ops 手册](../../docs/maizhishu/operations/03-script-manual.md)。

## 邮件与遥测

默认发件地址为 `no-reply@localhost`。启用真实 SMTP 前，请在应用运行环境显式设置 `FROM_EMAIL` 为经 SMTP 服务验证的组织域名邮箱，并配置邮件后端与服务器。保留 dummy 后端时，找回密码邮件不会递送。使用现场测试账号核对重置邮件送达和发件地址后再开放密码找回。

使用遥测及前后端 Sentry 默认关闭。请保持 `COLLECT_ANALYTICS`（旧配置也可能使用 `collect_analytics`）关闭，且不配置 `SENTRY_DSN`、`FRONTEND_SENTRY_DSN`，除非部署方有明确的监控安排。显式开启 `COLLECT_ANALYTICS` 会发往 `tele.labelstud.io`，载荷仅含固定路由名、HTTP 方法、状态码和是否运行于 Docker。旧订阅字段只保留历史值与 API 兼容，当前页面不提供订阅，应用不向原厂传递订阅偏好。

## 生产发布门槛

以下 `ops` 指仓库根目录的 `scripts/mzs/ops`。`deploy/migrate/upgrade/rollback/backup/restore` 默认只展示计划，变更须 `--run` 并在调用进程设置 `MZS_CONFIRM_MUTATION=YES`。确认变量仅当次传入，不要写入常驻环境或示例。镜像、环境文件、项目名和宿主目录在操作期间保持不变，先核对 shell 覆盖值。禁用直接 `compose up` 发布。

1. **始终强制授权**：`MZS_ACCESS_ENFORCED=true`。`config/preflight` 检查渲染后的 app、迁移、dispatcher 和全部 worker；容器入口与 Django 设置再次校验。不得通过旧镜像或开关退回只校验登录。TLS 由宿主代理终止，预检不验证证书、到期或热更新。
2. **先隔离再授权**：关外部入口、直连、私有下载及消费者。初装或存量扩表用 `ops migrate <env> --run`，只走一次锁定迁移，不发布应用。对正确组织执行 `manage.py mzs_role_mapping --dry-run [--organization-id ID]`，按组织、成员和用户内部 ID 复核清单，不输出邮箱或姓名。它只报告建议，没有 apply，种子角色不等于成员授权。通过已批准的管理流程真正分派、复核有效角色及拒绝清单；无可用管理员、无首位管理员引导流程、未完成映射时保持隔离并升级处理，不自动提权。
3. **核实后发布**：在隔离环境做双账号管理员登录、允许/拒绝和审计验证，保留证据。`deploy <env>`、`upgrade <env> <dump>`、`rollback <当前env> <旧镜像env>` 执行时另需 `MZS_ROLE_MAPPING_VERIFIED=YES`、`MZS_ADMINS_VERIFIED=YES`。脚本检查实际组织、每组织至少一名具备完整管理员权限的有效管理员，以及启用成员的有效授权。没有组织、启用却无权限的成员均阻断，后者含有意无角色者，须业务审查；不要为过检查随意授权。人工确认不替代数据库检查，数据库检查也不证明双账号实登。
4. **迁移后复核**：`ops drift <env>` 在数据库运行且应用镜像可用时启动临时迁移容器，执行原生 `check_schema_drift` 并记录原始错误与退出码；脚本只读，不补状态。`migrate/deploy/upgrade` 迁移后自动执行，回滚切换前用当前构建执行。只分类 `scripts/mzs/check_drift.py` 登记的完整迁移名；按项目缺状态还须当次 `MZS_FRESH_DB_VERIFIED=YES` 且实际零项目。非新库、已有项目、异步未完、索引或回填不符均停止，先查明再复核，不要补假状态。迁移可能已提交，失败不等于自动回退。

## 备份、升级与回滚

停写并排空后台任务后，`ops backup <env> <不存在的绝对目录> --run` 只生成 PG `database.dump`。保持停写，另存 uploads、私有目录、外部对象版本、安全配置和哈希清单。`ops restore <env> <dump> <新库名> --run` 先读目录，再由 bootstrap 创建 `labelstudio` 所有的新库，以该非超管单事务恢复；重名拒绝，失败可能留下空库，不自动删。另恢复文件到新卷/新路径，核对清单、属主和 UID 1001 读写，验证 Outbox、媒体和下载。目录可读不证明数据完整。不得将生产凭据或真实下载路径接入演练。

`upgrade` 只适用于**维护窗口**，不是滚动或金丝雀。人工隔离流量、停旧写入与消费者，确认任务兼容和同截点恢复后再执行。脚本验 dump 目录、正迁移、检查后强制重建无状态服务；不编排排空、切流或自动回退。检查失败保持隔离。`rollback` 另需 `MZS_ROLLBACK_AUTHZ_VERIFIED=YES`，必须已验证旧构建兼容扩展 schema、等价授权、维护门闩和两条清空路径均返回 `409 PURGE_CONFIRMATION_REQUIRED`。旧文件从当前环境生成，只改 `MZS_APP_IMAGE` 的固定摘要；项目、epoch、开关、数据服务等配置须完全一致。只停消费者并以当前配置切换 app/proxy，不逆迁移；验证后另行恢复兼容消费者。没有等价镜像时封闭所有受保护读写、媒体、直连和消费者。

`ops inspect <env> --json` 校验所有常驻服务及副本运行状态和已配置探针，失败输出 JSON 非零。回滚停消费者时应报告不完整。另核对队列延迟、磁盘、备份、推理、TLS、权限冒烟后才能开放流量。

## B3 Job 调度

`ops deploy` 包含原生 worker（`critical/high/default/low`）、dispatcher 和四个 MZS worker。Redis 有认证、AOF 和独立卷，仍应验证原生 RQ 恢复。app 与 worker 仅接内部网络，外部云存储、Webhook 和推理需另配受控出站。Dispatcher 每秒检查 PostgreSQL，恢复未认领消息及过期租约，Redis 恢复后自动补投。`manage.py mzs_dispatch_jobs --once` 执行一次检查和派发。检查 dispatcher 的 Redis 重试日志和 PostgreSQL 的 `mzs_job`、`mzs_job_outbox` 记录。RQ 面板只反映消息传递。

`ops deploy` 还会启动 `model-checks` 和 `import-sync-dispatcher`。前者每轮间隔 300 秒，仅轮询已启用的已登记端点，出站受 `MZS_MODEL_ALLOWED_ORIGINS` 限制。对私有推理端点，按部署环境注入 `MZS_MODEL_CREDENTIAL_ENV` 中登记的凭证变量。后者从 PostgreSQL 补投已提交的导入同步事件。旧成员应先执行 `mzs_role_mapping --dry-run` 并审核、分配角色，再开放生产流量。

应用、dispatcher 和 worker 使用同一个 `MZS_JOB_DEPLOYMENT_EPOCH`，默认为 `1`。需要隔离旧执行代码时，停止旧 dispatcher 和 MZS worker，调高此值后再启动这些进程和应用。保留 PostgreSQL 中的 Job 与 Outbox，dispatcher 会用新 epoch 重派可恢复工作。回滚镜像时也保持 epoch 单调递增。

B2/B4/B5 通过 `mzs.jobs.service.submit` 提交已校验的任务集合，使用 Django 配置 `MZS_JOB_HANDLERS` 将 Job 类型映射到 handler 的导入路径。Handler 接收 `Lease`，在工作边界调用 `checkpoint()`，通过 `publish()` 事务提交业务更新或发布引用。涉及项目或任务门闩的操作应在发布事务中遵循组织 → 项目 → Task → Job 的锁顺序。B3 使用 fixture handler 验证执行路径，生产 handler 随对应业务包接入。

## 交付根与演示补齐实例隔离

`MZS_DELIVERY_ROOT` 必须按数据库实例独占。演示补齐命令会在交付根写 `.root-owner`，并在数据库写同代的 `demo_gap_fill.root_owner` 标记；两者不一致、数据库处于 recovery 副本或实例身份证据不足时，填充拒绝写入，核销只保留并告警。若必须共享物理目录，必须为每个实例配置独立的 `MZS_DELIVERY_ROOT` 子目录并验证目录权限；不要让两个实例指向同一目录。普通 `mzs_collect_deliveries` 在根锁内读取活动 gap 清单并排除其 `planned_keys`/`artifact_keys`；清单不可读、身份/代次不符或 pending 时整体拒绝回收，检测到其他实例的根标记时也会拒绝回收。PostgreSQL 应用角色需有 `pg_control_system()`、`pg_control_checkpoint()`、`pg_is_in_recovery()` 执行权限。

R6 起，所有可能删除交付根产物的入口（普通 `mzs_collect_deliveries`、gap 核销、提交探针和受控处置）都先取得同一把根目录锁，在锁内重开连接，并用同一连接验证磁盘 `.root-owner`、数据库 owner marker、数据库 OID/recovery generation 与 `root_generation`，且状态必须为 `committed`；证据缺失一律拒绝删除。在线换库/原子替换数据库文件必须与这些操作互斥（换库脚本必须先取得同一 `gap_fill_lock` 并停掉采集/核销进程）；SQLite 身份绑定实际连接句柄，不再用 `stat(path)` 代替。填充在准备 COMMIT 前持久化 `commit_prepared` 阶段；无法证明未进入提交阶段时核销只保留，需用 `--discard-manifest <run_id>` 在人工确认后受控处置。旧 PG manifest 可用 `--archive-legacy-manifests` 仅归档清单，不删除产物。

R7 起，异库根不再被核销或普通回收改动；`.root-owner` 仅在证明同一实例、同一 `root_generation` 且同一首次未提交运行确认回滚时才移除。`--discard-manifest` 与 fill 共用根锁，并在 PostgreSQL 下等待组织行锁与 advisory 锁后用新连接重读证据；超时或不确定一律保留。历史 `prepared` 根不证明从未提交：有持久数据库 owner 或同代提交证据时保留双端 owner 与产物，能证明成功才修复为 `committed`，否则保留并告警。普通回收在根锁内尊重活动 manifest，按可信清单排除 planned/artifact keys；清单不可读、身份/代次不符或 pending 时整体拒绝。SQLite 只接受可验证的 VFS/驱动句柄绑定，无法绑定时拒绝破坏性回收。旧 R5 PostgreSQL owner 不得因同群同名或 TEMPLATE 副本自动绑定到当前 OID，只在单独批准并核验原实例/历史/制品、提供独立旧 OID 与批准引用后才允许成对迁移；已提交根 marker 不被新运行降级，普通回收也不删除 committed 根 marker。`0018_demo_gap_ledger` 要求 `id` 真正自动赋值并存在有效、非部分、单键全表 `organization_id` 唯一索引（允许合法表另有部分索引）；R5 已入账库须按 operations 文档先只读审计 `id` 身份/默认值与唯一索引，不合规时冻结 gap-fill 并走单独批准的修复计划，不自动删表或改写历史账本。
