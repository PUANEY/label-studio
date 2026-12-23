# 本地演示数据：`mzs_seed_demo`

仅用于开发 / 验收组织，不用于生产。它写入现有组织，复用该组织已启用的内置角色，不重建菜单，不修改原有用户或项目。8 位演示成员仅供人员列表和标注署名，没有可用密码或 API token。所有来源文本均为虚构，不含真实患者、客户、手机号或地址。

## 写入目标实例

先确认运行服务的数据库和私有交付目录。8082 当前以 `BASE_DATA_DIR=/private/tmp/ls-ui-data`、`DJANGO_DB=sqlite` 启动，交付目录未单独覆盖。若数据目录或 `MZS_DELIVERY_ROOT` 变化，下面的环境和 `--expect-*` 参数都要随之更新。先备份 SQLite，再从包含迁移和命令的代码执行：

```bash
export DJANGO_DB=sqlite BASE_DATA_DIR=/private/tmp/ls-ui-data
DB="$BASE_DATA_DIR/label_studio.sqlite3"
DELIVERY="$BASE_DATA_DIR/mzs-delivery"
.venv/bin/python label_studio/manage.py migrate mzs 0016_demo_seed_row --noinput
.venv/bin/python label_studio/manage.py mzs_seed_demo --organization 1 \
  --expect-database "$DB" --expect-delivery-root "$DELIVERY"
```

PostgreSQL 还必须传 `--expect-database-host` 和 `--expect-database-port`。命令核对实际连接的数据库名、主机（或本地 socket 目录）和端口。

重复执行时，命令核验台账里的行身份、当前组织、项目与任务关系、模型绑定以及有效交付文件。核验通过才报告 `unchanged`。演示交付沿用站点的快照和文件保留期（默认 7 天）。

`--reset` 在事务内锁定并核验演示记录。跨组织迁移、父子关系变更、同主键替换、外部引用和用户新增的关联记录都会导致拒绝。私有交付目录按文件键和校验值登记，遇到未登记文件、文件内容变更或其他交付引用时会拒绝重置。已过期清理或丢失的文件允许重建。重置后只移除校验通过的旧文件和空目录。运行期间请暂停对演示交付目录的手工修改。

升级前由 `0015` 版本生成的旧台账缺少可验证的行身份和文件清单。升级后命令会保留旧数据并拒绝自动接管。请使用新的演示组织，或先在备份副本中逐项核验旧数据及其引用，再由管理员处理。重建在提交前失败时，旧数据库记录和文件会保留，排除错误后可重试。若数据库已提交但回调报错，先运行不带 `--reset` 的命令核验已发布数据。若日志另有文件清理失败，请手工核对遗留文件和引用后再处理。

## 演示链路

- **客服意图**：18 条，10 条已提交、2 条跳过、2 条草稿；9 条离线预测，一些预测与人工判断不同。10 条正式标注归档为 JSON，取其中 5 条做 CSV 抽样复核。
- **合同要素**：16 条全部完成，8 条有预测；四类实体的偏移量来自实际合同段落。导出 16 条 JSON 与 8 条 CSV 抽样。
- **门诊分流**：12 条待标，6 条只有预测；没有正式标注，因此没有交付。
- **模型与任务中心**：3 条模型绑定、4 条目录记录。两条检查是出站策略拒绝演示地址的真实结果；无成功探测或实际推理。预测是明确标记的离线样本，自动预标和自动采纳保持关闭。9 条 Job 只显示终态：7 成功、1 失败、1 取消；过程在审计，Outbox 均关闭，不可重新投递这些演示 Job。
- **交付**：四单都已成功发布，因此每单均可下载正式标注包和 SHA-256 清单；包不吻合、任务尚未提交或只有预测的记录不会作为交付成品。

[8082 已认证 HTTP 与下载核验记录](../acceptance/evidence/demo-seed-8082.json)。当前前端首页使用项目、任务、完成率、存储四张卡；新增的待标、正式标注、模型、交付数均由 `/api/mzs/v1/overview` 按权限返回，本次不改首页卡片。SQLite 上以命令生成可下载的历史交付，现有在线交付 worker 的 PostgreSQL 快照要求不变。

## 对账基线

2026-12-22 确定的口径：演示数据的总量以现有库为准，共 **4 个项目、49 条任务**。

| 来源 | 项目数 | 任务数 |
|---|---|---|
| 原有项目「MZS Demo 文本分类」 | 1 | 3 |
| 本命令写入的三个演示项目（客服意图 18 条、合同要素 16 条、门诊分流 12 条） | 3 | 46 |
| 合计 | 4 | 49 |

核对时以三处数字一致为准：首页四卡、`GET /api/mzs/v1/overview` 的返回值、项目列表各行的数据量与已完成数之和。本命令写入的 3 个项目、46 条任务只是总量的一部分，不再单独作为验收基线。

## 2026-12-22 R5 交付根与实例身份契约

- **一个数据库实例独占一个交付根**：`MZS_DELIVERY_ROOT` 只能绑定一个已验证的数据库实例。gap-fill 会在交付根写入 `.root-owner`，同时在数据库 `AccessAudit(action=demo_gap_fill.root_owner)` 写入同一 `root_generation`；两者缺失、身份不符或代次不符时，填充拒绝写入，核销只保留并告警。
- **共享根必须做实例目录隔离**：若运维上必须共用同一物理目录，必须为每个数据库实例配置独立的 `MZS_DELIVERY_ROOT` 子目录（例如 `<root>/<instance-key>/`），并保证目录属主/权限可验证；不得让两个数据库实例直接指向同一目录。
- **普通回收感知 gap 活动清单**：`mzs_collect_deliveries` 在根锁内读取全部 gap manifest，排除其 `planned_keys`/`artifact_keys`；清单不可读、身份/代次不符或 pending 时整体拒绝回收。它仍只按自身配置根和到期/孤儿规则回收普通交付；若发现 `.root-owner` 属于其他实例或无法验证，普通回收会拒绝执行。部署上仍必须保证一个实例一个根。
- **PostgreSQL 权限要求**：应用数据库角色必须能执行 `pg_control_system()`、`pg_control_checkpoint()` 和 `pg_is_in_recovery()`，以读取 `system_identifier`、timeline 和恢复状态。取不到证据、处于 recovery 副本或身份不完整时，填充拒绝写入，核销/提交确认只保留并告警，不把“查不到 run marker”当成回滚。
- **SQLite 连接与内存库**：填充和核销在加锁后关闭旧连接并重新打开配置路径，避免配置路径被原子替换后仍使用旧连接核销；内存库按连接绑定，不允许跨连接自动核销。
- **旧库诊断**：8082 既有演示数据没有 gap ledger 归属时，命令明确拒绝采用并提示需要单独批准的回填计划；R3 已有 ledger 但缺 R4 task map 时，提示 `legacy R3` 与 task-map 回填要求，不猜测任务归属。
- **快照完整性**：未过期且未撤销的 gap 交付在数据库持久化 `snapshot.json`/`tasks.json` 内容摘要；填充复核会校验摘要，内容被篡改或摘要缺失时拒绝继续。
- **迁移兼容**：`0018_demo_gap_ledger` 保持原名与原依赖；若数据库已通过旧集成 `0020_demo_gap_ledger` 建好同结构账本表但未应用 `0018_demo_gap_ledger`，迁移会校验表结构、唯一约束与账本行值后原地接续，不删表、不盲目 `--fake`。

## 2026-12-22 R6 破坏性入口、提交阶段与身份绑定

- **所有删除入口共用锁与新鲜连接**：`mzs_collect_deliveries`、`mzs_fill_demo_gaps --reconcile`、提交探针和 `--discard-manifest` 都取得同一根目录锁，在锁内重开连接，用同一连接校验 `.root-owner`、数据库 `demo_gap_fill.root_owner`、数据库 OID、recovery generation、`root_generation` 与 `committed` 状态，并持锁到删除结束；证据缺失或身份不符时拒绝删除。
- **在线换库互斥**：数据库替换/原子换回必须与破坏性操作互斥；换库脚本先取得同一 `gap_fill_lock` 并停止采集/核销进程。SQLite 身份绑定实际连接句柄（缓存打开句柄的文件身份），`stat(path)` 不再代表旧连接；换库后旧连接仍指向旧 inode，会被识别并拒绝。
- **提交阶段 journal**：填充在离开事务、准备 COMMIT 前写入 `phase=commit_prepared`。核销仅在身份可证、互斥有效且阶段能证明未进入提交路径时自动清理；`commit_prepared` 或结果未知时保留，人工确认无提交后使用 `--discard-manifest <run_id>` 受控处置。提交响应丢失且探针确认已提交时，在锁内先原子恢复同代 committed 磁盘 marker，再退役 manifest，不删除产物。
- **数据库身份与旧 manifest**：PostgreSQL 身份包含 `system_identifier`、timeline、`database_oid`，`recovery_generation` 绑定 OID；同库名新 OID、恢复重放或身份不符一律拒绝。已提交根的数据库 owner marker 丢失时拒绝自动重建所有权；旧 manifest 缺 `root_generation` 时只保留，或仅在有独立提交证据时仅退役 manifest 且不自动删文件。旧 PG manifest 可用 `--archive-legacy-manifests` 仅归档（不删产物）；只读副本分支不执行 `SELECT FOR UPDATE`，按绝对截止时间重算并只做归档/保留。
- **快照摘要**：填充在 staging 阶段固定 `snapshot.json`/`tasks.json` 摘要，发布后立即用同一固定摘要校验；过期/撤销语义不变。

## 2026-12-23 R7 异库保护、处置锁与账本审计

- **异库不碰产物和 owner marker**：当前数据库不是交付根的已验证 owner 时，`--reconcile` 与普通 `mzs_collect_deliveries` 都只报告身份冲突并保留 `.root-owner`、数据库 owner marker、manifest 和全部产物。只有同时证明同一实例、同一 `root_generation`，且同一首次未提交运行已确认回滚时，才允许移除 `.root-owner`；没有 manifest 目录时不再把异库根误判为“无主”而删标记。
- **受控处置共用互斥并等待在途事务**：`--discard-manifest` 与 fill 使用同一把根锁；PostgreSQL 在根锁内用新连接重读 owner/run/artifact 证据，并在事务内按组织行锁 + advisory 锁等待前序事务结束。等待超时、run marker 或 artifact 引用仍可读时一律保留；读不到未提交记录不能作为“已回滚”证据。处置成功后根 owner 为 `committed` 时保留根 marker，只退役 manifest/产物。
- **SQLite 身份绑定实际打开句柄**：通过 SQLite 文件控制句柄取得当前打开文件的 `dev:inode`，不再只依赖路径 `stat`；首次取值前发生原子换库也能识别。若平台无法提供句柄文件身份，身份标记为不完整，破坏性回收拒绝执行；在线替换数据库文件必须先取得同一根锁或与回收进程互斥。
- **旧 PG owner 不得自动接管**：旧 R5 owner marker 缺 `database_oid`/recovery generation 时，即使同群、同名、同 timeline/host/port 也只有只读报告，不得自动绑定到当前 OID；同群 TEMPLATE 副本不构成独立物理证明。接管必须通过单独批准的核验流程确认原实例、历史与制品，并在批准证据中提供独立旧数据库 OID 与批准引用后才允许成对迁移，保留原 `root_generation` 与 committed 状态。旧 manifest 归档在 owner 未验证时也只报告、不迁移/归档。已提交根 marker 不被新一次运行降级为 `prepared`，普通回收也不删除持久的 committed `.root-owner`。
- **历史 prepared 与活动 manifest 保护**：`prepared` 根状态不证明运行从未提交。存在持久数据库 owner 或同代提交证据时，`--discard-manifest` 保留双端 owner 与产物；只有能证明成功时才把根 marker 修复为 `committed`，否则保留并告警。仅无历史 owner 的可证明首次创建回滚才允许移除 owner。普通回收在根锁内读取全部 gap manifest，排除其 `planned_keys`/`artifact_keys`；manifest 不可读、身份/代次不符或 pending 时整体拒绝回收，不以文件 mtime 代替事务终结。
- **SQLite 句柄绑定收紧**：只接受经私有临时连接校准的 VFS/驱动句柄绑定（校验 method table 与描述符字段），不做“进程内唯一候选”或扫描目标 `sqlite3_file` 猜 fd；空库、同时打开多条连接、不支持 VFS 或无法绑定时身份不完整，破坏性回收拒绝执行。
- **快照摘要先固定**：转换前固定初始摘要，转换与发布共用同一份不可变冻结输入，转换后与发布后都重验初始摘要；转换读取后替换源文件会被拒绝。
- **快照固定输入**：格式转换与摘要计算都读取同一份 staging 内冻结副本，发布后再校验固定摘要；转换读取与摘要之间替换源文件会被拒绝。
- **0018 账本身份与 R5 已入账库审计/处置计划**：`0018_demo_gap_ledger` 要求 `id` 真正自动赋值（SQLite 必须为 `INTEGER PRIMARY KEY` rowid 别名，用 `PRAGMA index_list` 的 `pk` origin 拒绝 INT/`DESC`/`WITHOUT ROWID` 等伪主键；PostgreSQL 按实际 relation OID 检查有效 identity/默认值，不能只“关联了 sequence”），并要求 `organization_id` 存在有效、非部分、单键全表唯一索引。PostgreSQL 通过实际 relation OID 解析索引（不按 `current_schema()` 猜表名），合法表另有一个部分唯一索引时不会被误拒；只有部分唯一索引时才拒绝。对已经由 R5 入账的数据库，升级前先做只读审计：
  - PostgreSQL：检查 `mzs_demo_gap_ledger.id` 的 `is_identity`、`identity_generation`、`column_default`，以及 `pg_indexes` 中带 `WHERE` 的 `organization_id` 唯一索引；
  - SQLite：检查 `PRAGMA table_info('mzs_demo_gap_ledger')` 中 `id` 是否为 `INTEGER PRIMARY KEY`，并用 `PRAGMA index_list('mzs_demo_gap_ledger')` 的 `origin`/`partial` 与 `PRAGMA index_info(...)` 校验列。
  - 处置：审计通过再继续升级；任一不符即冻结该库 gap-fill，保留既有账本行与 root owner 证据，备份后由单独批准的修复计划修正列身份/默认值或清理不合适的唯一索引，不自动删表、不自动改写历史账本行、不把“有 sequence”当作可安全升级。
