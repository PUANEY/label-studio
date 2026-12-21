# O1 本地隔离演练记录

日期：2026-12-21（本机时区 +08:00）  
范围：本地 `feat/maizhishu` 工作树；不推送、不切分支；只使用已有 `mzs-pg`（PG 15）连接和本次创建的唯一隔离库。未改业务库 `labelstudio`，未停止/删除 `mzs-pg` 或 `mzs-redis`。演练未使用 Compose 新建数据库服务：当前部署样例要求审查过的镜像 digest、外部 secret/storage 及正式 HTTPS proxy，样例值不可运行。

## 变更

- `scripts/mzs/ops`：新增 deploy/migrate/backup/restore/upgrade/rollback/inspect 入口。变更默认为 plan-only；执行须 `--run` 与 `MZS_CONFIRM_MUTATION=YES`。restore 要求不存在的目标库；rollback 使用单独旧环境文件并保留 schema，不逆迁移，执行还需 `MZS_ROLLBACK_AUTHZ_VERIFIED=YES`。
- `scripts/mzs/check-config.py`：preflight 明确报告 HTTPS proxy、证书与续期不在当前 Compose 里验证。
- `deploy/mzs/README.md`：更正运维入口的 plan/执行语义并声明当前备份仅含 PG、不含上传及私有存储。

## 实跑证据

隔离库名：`mzs_o1_drill_1797835129`；隔离恢复库：`mzs_o1_drill_1797835129_restore`。两者均由本次创建，基于现有 PG15 容器；演练结束已清理。

1. 新库执行完整 Django `migrate --noinput` 成功。MZS 序列记录为 `0001_initial`、`0002_seed_catalog`、`0003_job_bus`、`0004_project_ops`、`0005_model_registry`、`0006_prelabel_output`。只验证，不改动 `0005/0006` 源文件。
2. 对同一隔离库重复执行 `migrate --noinput`：`No migrations to apply.`；`migrate --check` 成功退出，确认幂等。
3. 在演练库写入隔离探针，生成 PostgreSQL custom dump（424 KiB），`pg_restore --list` 可读；恢复到新库后查询得到 `drill=isolated-data-check`，内容一致。归档 SHA-256：`ea13c3f17d876a7cd77d481738ca05dc5ae46860fb60ccea787feda661bf9917`。归档位于临时目录且已清理。
4. 用独立 `/tmp` 测试 env/secret/storage 路径实跑 `ops config` 和 `ops preflight`，静态规则、必需文件及 secret 形状通过；preflight 同时提示 TLS 缺口。`migrate`、`upgrade`、`rollback` 和 `backup` plan 均输出 plan-only 未触碰资源。`inspect --json` 对当前没有对应 Compose 服务的项目输出机器可读 `ok:false` 并以 1 退出。
5. `bash -n scripts/mzs/ops` 成功。

## 发现与未完成项

- `manage.py check_schema_drift` 在此新空库失败退出 1：报告 0 missing columns、0 non-terminal async migrations，但有 5 条已记录、没有 `AsyncMigrationStatus` 行的既有异步迁移（`ml_models.0011`、`projects.0026`、`tasks.0033/0035/0045`）。这不是 MZS migration 失败；按任务约束未改 app/业务迁移。需确认此命令对于全新库的预期/是否应有补充执行器，之后再复测。
- 备份入口当前只备份 PG，不含 `/label-studio/data` uploads 卷或 `MZS_PRIVATE_STORAGE_DIR`。虽然数据库备份/恢复隔离数据实测通过，但在媒体与 DB 一致性截点前，此入口**不能作为完整业务备份**。应补宿主机存储快照/归档与隔离恢复、权限/哈希核对后再放行 O1 完整备份验收。
- Compose stack 的 `deploy`、真实迁移容器、`upgrade --run` 和 `rollback --run` 未实跑：没有已审查可用的应用镜像 digest/Compose host prerequisites；贸然启动会创建或使用另一套数据库，违反只用隔离资源的边界。升级/回滚只做 plan 验证，不冒称真实执行；需有镜像和独立 compose stack 后重做。
- HTTPS 站点域名只是配置校验。无证书、外部代理/续期配置和 TLS 实际请求，HTTPS/证书列为明确缺口。
- `inspect --json` 当前先实现 Compose 可查询性及非空服务判定，不含完整健康状态、worker/queue lag、磁盘水位、证书期限、备份可读性和权限冒烟；完整机器巡检仍待补齐。
- `restore` CLI 与 Compose secrets/PG bootstrap 在本地实际服务栈上未实测；上述 pg_dump/pg_restore 是直接对隔离 PG 容器运行，已实测读写路径。

## 复跑提示

在有正式、隔离且 digest 固定的 Compose env 后，可先运行 `scripts/mzs/ops preflight <env>`；为实际变更需人工确认后设置 `MZS_CONFIRM_MUTATION=YES` 并附加 `--run`。升级需提供通过 `pg_restore --list` 的备份文件。rollback 还需第二份先前镜像 env 文件和等价授权验证。现有 `mzs-pg` / `mzs-redis` 属于共享资源，严禁对其执行 Compose down、volume prune 或清理既有数据库。
