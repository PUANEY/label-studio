# O1 单机基础环境

`compose.yml` 使用现有 Label Studio 镜像的 uWSGI、Nginx 和锁定迁移入口。Nginx 回环端口承接主机上的 HTTPS 代理，并由镜像提供静态文件。站点代理需覆盖客户端提供的 `X-Forwarded-Proto` 为 `https`、校验预期 `Host`，并保留正确的站点 Host。现场代理、证书与续签纳入后续演练。

## 配置与预检

1. 从 `compose.env.example` 拷贝一份外部配置。填入已审查并预载入的应用、官方 PostgreSQL 16、官方 Redis 7 镜像摘要，以及站点域名。示例摘要只用来渲染配置。PostgreSQL 16 的数据目录挂载为 `/var/lib/postgresql/data`。
2. 在代码目录外准备私有宿主机目录及独立秘密目录。`MZS_PRIVATE_STORAGE_DIR` 应可由应用容器 UID 1001 读写，且不在 HTTP 静态路径下。应用与 worker 共享这个目录和原生 `uploads` 卷。`MZS_PRIVATE_STORAGE_ROOT` 是 B5 待接入的路径约定。已有上传仍走原生路径，生产媒体的对象级授权由 B1 接入。
3. 在 `MZS_SECRETS_DIR` 下配备四个独立的单行文件 `db_bootstrap_password`、`db_app_password`、`redis_password`、`django_secret_key`，每个至少 64 个随机小写十六进制字符。限制宿主目录的遍历权限，在目标 Docker 实现下核对每个容器的运行用户可读其挂载的秘密。普通 Compose 文件型 secrets 是绑定挂载，容器内可读性受宿主权限影响。脚本只验证文件存在和内容形态。PG 初始化脚本只在空数据卷执行，为应用创建专用非超级用户和数据库。
4. 运行 `scripts/mzs/ops config deploy/mzs/compose.env.example` 做纯静态检查。替换现场路径后，用 `scripts/mzs/ops preflight <环境文件>` 额外检查目录和秘密文件。现场另核对 UID/GID、镜像架构与摘要、磁盘余量、证书、时间同步、入站防火墙和出站白名单。

独立推理接入时先使用 ONNX Runtime CPU，GPU 与国产化适配按客户提供的硬件清单实测。端到端验收沿用 W0 的可配置批量和保留期口径，见 [W0 契约](../../docs/maizhishu/contracts/README.md)。

## 演练顺序

`ops deploy`、`ops migrate` 和 `ops rollback` 仅渲染配置、预检并打印操作计划。运维在隔离环境使用同一 Compose 文件分阶段执行，先起 `db redis` 等健康，然后使用 `--profile ops run --rm migrate` 运行单次锁定迁移，再启动 `app worker proxy`。旧库先验证备份恢复和兼容迁移窗口。Web 和 worker 入口不执行迁移。先完成原生迁移队列中的 DDL，再运行 `python3 /label-studio/label_studio/manage.py check_schema_drift`。`/health/` 只检查进程可达。首次空库在隔离入口使用 `label-studio init` 交互创建组织所有者，密码从终端提示输入。配置默认要求邀请链接。开放流量前验证登录、静态资产、原生导入导出、受保护上传和队列执行。替换 app 容器后同时重建或重载 Nginx，更新 upstream IP。

原生 worker 消费 `critical/high/default/low`。启用 `--profile mzs-jobs` 会运行 dispatcher 和四个独立的 MZS worker。Redis 有认证且仅接内部网络，使用 AOF 和独立数据卷。Redis 重启、落盘窗口或卷故障仍可能影响原生 RQ，现场应验证原生任务的恢复方式。目标环境待评估数据盘容量、多机共享、TLS 以及 Redis/原生队列可靠性。当前 app 与 worker 仅接内部网络，外部云存储、Webhook 和推理需要另配受控出站。回滚以已验证兼容、具备等价授权能力的应用镜像为前提，保留数据库 schema 与文件。无法满足该前提时，隔离受保护的读写、下载及后台消费者。## B3 Job 调度

迁移成功后使用 `docker compose --env-file <环境文件> -f deploy/mzs/compose.yml --profile mzs-jobs up -d` 启用调度服务。Dispatcher 每秒检查 PostgreSQL，恢复未认领消息及过期租约，Redis 恢复后自动补投。`manage.py mzs_dispatch_jobs --once` 执行一次检查和派发。检查 dispatcher 的 Redis 重试日志和 PostgreSQL 的 `mzs_job`、`mzs_job_outbox` 记录。RQ 面板只反映消息传递。

应用、dispatcher 和 worker 使用同一个 `MZS_JOB_DEPLOYMENT_EPOCH`，默认为 `1`。需要隔离旧执行代码时，停止旧 dispatcher 和 MZS worker，调高此值后再启动这些进程和应用。保留 PostgreSQL 中的 Job 与 Outbox，dispatcher 会用新 epoch 重派可恢复工作。回滚镜像时也保持 epoch 单调递增。

B2/B4/B5 通过 `mzs.jobs.service.submit` 提交已校验的任务集合，使用 Django 配置 `MZS_JOB_HANDLERS` 将 Job 类型映射到 handler 的导入路径。Handler 接收 `Lease`，在工作边界调用 `checkpoint()`，通过 `publish()` 事务提交业务更新或发布引用。涉及项目或任务门闩的操作应在发布事务中遵循组织 → 项目 → Task → Job 的锁顺序。B3 使用 fixture handler 验证执行路径，生产 handler 随对应业务包接入。
