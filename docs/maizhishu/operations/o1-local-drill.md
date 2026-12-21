# O1 本地隔离演练记录

## 2026-12-21 第二轮：PG16 与生产门禁

**结论：仅下列隔离路径已验证，未签收生产。** 本轮使用 `feat/maizhishu` 当前树，Compose v5.1.2、arm64，独立项目 `o1afsmkhgl`。仅为本机 `.venv` 另加临时回环随机端口，不改生产端口；没有连接或启停共享容器、使用既有卷。下方第一轮记录是历史基线，缺口以本节为准。

### 真实测试

- 启动前核对本地 RepoDigests：`postgres@sha256:ecbbbb0453093dc78b6b392958709fe7a7c631c1e860f0123ef4938c2c5246ea`、`redis@sha256:4d25e2fe601f7ffaeb4437cb6ced3518bc36edf34ebe98863c80836943d94529`。新卷执行本仓 PG 初始化和 Redis 启动脚本，两个健康检查均通过。PG 16.16，应用角色 `labelstudio` 是库 owner，非超级用户，无建库、建角色权；Redis 8.6.3，只代表本地镜像，不替代目标 Redis 7 验收。
- 旧 `ops config` 对 `false` 返回成功，旧 `inspect --json` 只见 DB/Redis 也报成功且回显 Command、Labels。修后 `config/preflight` 对正确隔离环境成功，显式关闭授权被拒绝；未确认角色和管理员的 `deploy --run` 在 up 前被拒绝。真实双服务 `inspect --json` 返回 `ok:false`、退出 1，逐项列出 8 个缺失服务，无命令、标签或原始 stderr。
- 本机 `.venv` 连接独立 PG，关闭 Redis 异步执行和版本检查，`migrate --noinput`、重复迁移（无待执行）、`migrate --check` 通过；426 条迁移记录，MZS 到 `0007_delivery`。本机 `sitecustomize` 提示缺可选 coverage，未阻断命令。没有用真实应用镜像跑锁定迁移或 Redis 异步迁移。
- 旧 `restore/upgrade --run` 对合法归档均复现 `pg_restore: could not open input file "-"`。修后全程无应用、worker 或外部写入；PG 清单表 `o1_manifest` 存两条样本路径和哈希，截点前后其它同库会话数均为 0。执行 `ops backup <env> <新绝对目录> --run`，目录 0700、文件 0600，custom dump 441492 字节；同一停写窗口用临时离线容器将只读 uploads 卷和 private 绑定目录另做 tar。
- `ops restore <env> <目录>/database.dump o1_restore --run` 恢复成功，库和 108 张 public 表的 owner 均为 `labelstudio`，迁移数 426、19 条 FINISHED、Outbox 0。新 uploads 卷与新 private 目录解包，两文件 SHA-256 与恢复库清单一致。初次 UID 1001 可读但新 uploads 卷根为 0:0、不可写；仅将恢复卷根改成 1001:0 后以 `1001:0` 在两个目录创建文件成功，样本均 0600，重读哈希未变。宿主绑定目录须以实际应用身份验证，不能只看 root 视角。
- 重用备份目录退出 2，重用 `o1_restore` 被原子建库拒绝（退出 1），未授权恢复退出 2。截断到 431104 字节的归档能通过目录检查，但单事务恢复遇 EOF 退出 1，`o1_bad` 的 public 表数为 0。失败后先检查遗留空库，勿覆盖重试。
- 本机临时自签 `SAN=DNS:localhost`、回环 HTTPS 测试端点：仅为本次客户端指定证书时 `/health/` 204；默认信任拒绝自签，指定证书但使用 127.0.0.1 拒绝名称不匹配。未修改系统信任。不是生产域名、应用或反向代理测试。

| 同截点样本 | SHA-256 |
|---|---|
| database.dump | `2c6e9cdb3b963e143425ab1a005bb4dca910dd41d0766b0c2d56a3e33c3266e5` |
| storage.tar | `891cd4064d7e25459f0a64ea963690b92a10ab8662ac4bfdaa41da4804945a36` |
| uploads/sample.bin，4096 B | `4461452982e1020128fce62b8afbdaa853bb39da33a3fb8bb28fef048034fefb` |
| private/sample.bin，8192 B | `51a4ccfa20575fc98232a4a3e3795cf539046e150e87dc4bb85b3636010d3502` |

### 漂移判据及复跑

`scripts/mzs/ops drift <env>` 调用临时迁移容器中的 `check_drift.py`。在同一个只读、可重复读快照里运行原生 `check_schema_drift`，保留报告、CommandError 和原始返回码，再用原生命令的数据函数复核。新库和恢复库原生均为 **1**（0 缺列、0 非终态、5 条缺状态），不宣称原生命令通过。只允许下列完整名称，缺列、非 FINISHED、额外缺状态、无法证实的结果均阻断；不写 AsyncMigrationStatus。

| 完整迁移名 | 缺状态时必须同时满足的证据 |
|---|---|
| `projects.0026_auto_20231103_0020`、`tasks.0033_annotation_updated_by_fill` | 每个项目才生成状态；仅限有新库来源证据、当次 `MZS_FRESH_DB_VERIFIED=YES`、实际零项目。已有项目后缺状态仍拒绝，不据当前字段倒推历史。 |
| `ml_models.0011_thirdpartymodelversion_model_provider_connection` | 不写状态。OpenAI/AzureOpenAI 适用版本为空，或同组织、同 provider（Azure 另匹配 deployment_name）的候选唯一且等于实际关联。无候选、歧义、空关联均交业务判定。 |
| `tasks.0035_auto_20221221_1116` | 不写状态。需 `btree_gin`、`pg_trgm` 和 `tasks_annotations_result_proj_gin`：`gin (project_id, ((result)::text) gin_trgm_ops)`。`SKIP_BTREE_GIN_EXTENSION=1/yes/true` 仅跳过装扩展，仍查索引；`full` 跳过整项，不能凭环境值证明历史，阻断待 DBA 确认。 |
| `tasks.0045_auto_20231124_1238` | 不写状态。`task_comple_project_0bc0be_idx` 对应 btree `(project_id, completed_by_id)`，`task_comple_task_id_a6bdec_idx` 对应 btree `(task_id, id)`。三索引均对照 `public.task_completion` 的完整 `pg_get_indexdef`，要求 valid、ready、live。 |

复跑仅用本机新建的隔离 PG 空库，按 [部署说明](../../../deploy/mzs/README.md) 准备独立项目、镜像、密钥和目录。用临时覆盖文件把测试 DB 映射至 `127.0.0.1` 随机端口，生产配置不发布 DB。为本机命令单独设置 `DJANGO_DB=postgresql`、`POSTGRE_HOST=127.0.0.1`、`POSTGRE_PORT`、`POSTGRE_USER=labelstudio`、安全注入 `POSTGRE_PASSWORD`、外部 `LABEL_STUDIO_BASE_DATA_DIR`，禁用其它连接覆盖。先迁移、停写备份，再用 `ops restore` 创建**可销毁的空副本** `o1_checks`。不要在共享或有业务数据的库运行故障注入。

```sh
export PYTHONPATH="$PWD/label_studio" DJANGO_SETTINGS_MODULE=core.settings.label_studio
export LATEST_VERSION_CHECK=false REDIS_ENABLED=false MZS_ACCESS_ENFORCED=true POSTGRE_NAME=o1_checks
.venv/bin/python -B label_studio/manage.py migrate --noinput
MZS_FRESH_DB_VERIFIED=YES .venv/bin/python -B scripts/mzs/check_drift.py
MZS_DISPOSABLE_DB=o1_checks .venv/bin/python -B scripts/mzs/drill_pg.py
python3 -B scripts/mzs/test_ops.py
```

实跑 `drill_pg.py`：空库、有效管理员测试授权和 Azure 匹配回填正例通过；15 个预期拒绝包括新库未确认、已有项目、full 跳过、缺列、STARTED/NULL、额外丢失 `tasks.0052` 状态、三索引分别缺失、列顺序错误、无组织、只跑角色 dry-run、未映射成员和缺回填。故障注入在事务内回滚（序列可推进），复查组织和项目均 0、19 条 FINISHED。未向业务库写状态。

备份截点为 `0007`。复测期间工作树新增 `0008_purge_confirmation_scope`，旧副本实报 `mzs_purge_confirmation.scope_digest` 缺列并退出 1。仅在 `o1_checks` 应用现有 `0008` 后，`migrate --check` 与上述正负例再次通过。未改业务迁移或原备份。

### 替身测试和未完成项

`python3 -B scripts/mzs/test_ops.py` 依赖 Docker Compose 进行真实 config 渲染，其余 Docker 操作由临时替身记录。旧版复现 22 个失败断言，修后 5 组通过：数组/JSONL、空/单项/不健康/坏输出、授权确认、deploy/upgrade/rollback 的 `--run` 分支、迁移或检查失败停止、项目/epoch/权限/端口/数据镜像变更拒绝。升级先验归档再仅正迁移，回滚不迁移，停消费者并只以旧应用摘要切 app/proxy，二者不重建 DB/Redis。**没有真实镜像切换。**

- 现有 Dockerfile 构建限时 55 秒，`docker/dockerfile:1` 仅下载 2.10/13.93 MB，未得应用镜像。需审查过的新旧镜像，补离线安装、真实容器部署和升级回滚、队列扩容与幂等、旧授权与双清空 409 回归。当前升级仅维护窗口重建，无自动排空、金丝雀或滚动保障。
- `ops backup` 仍仅含 PG；文件另存。样本恢复不等于生产全量恢复，仍缺真实媒体授权、外部对象和安全配置恢复、非空 Outbox 重放、epoch 隔离、RPO/RTO。TLS 换证、正式代理、磁盘/队列/推理/备份/权限巡检待实测。
- **需确认**：首位管理员引导和存量角色实际写入流程、双账号验证、有意无角色清单；存量项目逐项状态与 `label_config_hash`、`updated_by_id` 历史回填判据；缺候选或多候选的模型、扩展豁免和等价索引定义。未确认不发布，不提供虚构 apply 命令。

## 第一轮 PG15 手工演练（历史记录）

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
