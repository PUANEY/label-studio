# 运维手册

> **能力点 CP-11 · 无截图 · 状态：运维工具链已提供（部署、初始化、扩容、HTTPS、巡检、备份恢复、更新与回滚）**

本手册面向实施工程师和运维人员：从一台干净的主机把平台装起来，完成首次管理员初始化、日常巡检与证书换新、扩容、备份恢复、更新与回滚。运维入口统一为仓库中的 `scripts/mzs/ops`，配置模板位于 `deploy/mzs/`。

## 目录

| 章节 | 内容 |
|---|---|
| [01 部署拓扑与启动顺序](./01-deployment-topology.md) | 组件、端口、依赖关系、启动顺序、单机与多机部署 |
| [02 环境要求与容量规划](./02-environment-and-capacity.md) | 硬件 / OS / 网络要求、离线安装包内容、可配置的容量与限额默认值 |
| [03 部署脚本手册](./03-script-manual.md) | `scripts/mzs/ops` 全部子命令：config / preflight / drift / migrate / bootstrap / deploy / scale / https / inspect / backup / restore / upgrade / rollback |
| [04 备份、恢复与回滚](./04-backup-restore-rollback.md) | 备份、隔离恢复演练、更新与回滚流程及审批要求 |
| [05 故障排查](./05-troubleshooting.md) | 按症状查原因：登录、权限、后台任务、推理、交付、存储、证书等 |
| [06 安全基线](./06-security-baseline.md) | 生产环境必须修改的默认值、密钥管理、网络暴露面与审计 |

## 运维原则

1. **示例配置不能直接用于生产。** 仓库自带的 `docker-compose.yml` 是开发示例；生产使用 `deploy/mzs/compose.yml`（固定镜像摘要、离线拉取、内部网络、带认证的 Redis、完整后台 worker、代理与 HTTPS 端口仅绑定回环地址）。
2. **数据库是业务真相。** PostgreSQL 保存任务、标注、后台任务状态与权限；Redis 只传递执行信号。
3. **先备份再变更。** 迁移、升级、扩容、回滚前都要执行备份并确认可读；恢复流程先在隔离环境演练。
4. **破坏性操作需要审批。** `deploy`、`migrate`、`bootstrap`、`scale`、`https --install`、`backup`、`restore`、`upgrade`、`rollback` 默认只输出计划，执行需 `--run` 与 `MZS_CONFIRM_MUTATION=YES`；发布类操作另有角色/管理员核对确认变量。
5. **不在命令行或日志中出现密钥。** 密钥与管理员初始密码通过受限文件或标准输入传入，不经过命令行参数。

## 标准上线顺序（速查）

```sh
# 1. 检查配置与宿主机前置文件（私有存储、密钥、TLS 证书）
scripts/mzs/ops preflight /etc/mzs/compose.env

# 2. 执行数据库迁移（同时拉起数据库与 Redis）
MZS_CONFIRM_MUTATION=YES scripts/mzs/ops migrate /etc/mzs/compose.env --run

# 3. 创建首位组织与管理员（密码文件权限 600，避免出现在命令行）
MZS_CONFIRM_MUTATION=YES scripts/mzs/ops bootstrap /etc/mzs/compose.env \
  --email admin@example.com --organization 迈智数 --password-file /etc/mzs/admin.pw --run

# 4. 校验 HTTPS 证书
scripts/mzs/ops https /etc/mzs/compose.env --check

# 5. 发布应用、worker、调度器与代理
MZS_CONFIRM_MUTATION=YES MZS_ROLE_MAPPING_VERIFIED=YES MZS_ADMINS_VERIFIED=YES \
  scripts/mzs/ops deploy /etc/mzs/compose.env --run

# 6. 巡检
scripts/mzs/ops inspect /etc/mzs/compose.env --json
```

后续日常操作：

```sh
# 扩容无状态副本
MZS_CONFIRM_MUTATION=YES scripts/mzs/ops scale /etc/mzs/compose.env app=3 worker-batch=2 --run

# 证书换新（先由外部 CA/ACME 取得新证书，再安装并热重载代理）
MZS_CONFIRM_MUTATION=YES scripts/mzs/ops https /etc/mzs/compose.env \
  --install /path/new/fullchain.pem /path/new/privkey.pem --run

# 停机备份数据库
MZS_CONFIRM_MUTATION=YES scripts/mzs/ops backup /etc/mzs/compose.env /backup/20261225 --run

# 维护窗口更新与回滚
MZS_CONFIRM_MUTATION=YES MZS_ROLE_MAPPING_VERIFIED=YES MZS_ADMINS_VERIFIED=YES \
  scripts/mzs/ops upgrade /etc/mzs/compose.env /backup/20261225/database.dump --run
MZS_CONFIRM_MUTATION=YES MZS_ROLE_MAPPING_VERIFIED=YES MZS_ADMINS_VERIFIED=YES \
MZS_ROLLBACK_AUTHZ_VERIFIED=YES \
  scripts/mzs/ops rollback /etc/mzs/compose.env /etc/mzs/previous.env --run
```
