# 03 部署脚本手册

> **状态：** 运维入口 `scripts/mzs/ops` 已提供完整子命令（配置检查、迁移、首位管理员初始化、部署、扩容、HTTPS 证书、巡检、备份/恢复、更新、回滚）。所有会改变环境的操作默认只输出计划，必须显式 `--run` 执行。

## 通用约定

- 调用形式：`scripts/mzs/ops <子命令> <compose 环境文件> [参数] [--plan|--run]`。环境文件从 `deploy/mzs/compose.env.example` 复制到代码目录之外；脚本固定使用 `deploy/mzs/compose.yml` 并启用 `ops` 与 `mzs-jobs` profile。
- **生产始终强制授权。** `MZS_ACCESS_ENFORCED=true`；`config` / `preflight` 检查渲染后的应用、迁移、调度器和全部 worker；容器入口与 Django 设置再次校验。
- **默认只出计划。** 不带 `--run` 时只打印将要做什么；执行需 `--run` 且调用进程设置 `MZS_CONFIRM_MUTATION=YES`。
- **发布确认。** `deploy`、`upgrade`、`rollback` 额外要求 `MZS_ROLE_MAPPING_VERIFIED=YES` 与 `MZS_ADMINS_VERIFIED=YES`，并在执行前做数据库授权检查；`rollback` 还要求 `MZS_ROLLBACK_AUTHZ_VERIFIED=YES`。确认变量只在当次传入，不写入环境文件。
- **密钥不经过命令行。** 数据库/Redis/Django 密钥是 `MZS_SECRETS_DIR` 下的单行文件（至少 64 个小写十六进制字符）；管理员初始密码通过 `chmod 600` 的文件由标准输入传入。
- 退出码：用法错误、缺少确认变量或前置文件检查失败返回 `2`；计划模式、检查不通过或操作失败返回 `1`。

## 子命令一览

| 子命令 | 用途 |
|---|---|
| `config` | 静态检查 Compose 配置（镜像摘要、离线拉取、端口回环、内部网络、授权开关） |
| `preflight` | 静态检查 + 私有存储目录、密钥文件、TLS 证书文件检查 |
| `drift` | 迁移后结构、异步状态与授权复核（只读） |
| `migrate` | 执行一次性数据库迁移并复核 |
| `bootstrap` | 初始化空库的首位组织与管理员 |
| `deploy` | 首次发布：数据库/Redis → 迁移 → 发布复核 → 应用、worker、调度器、代理 |
| `scale` | 调整无状态应用 / worker 副本数（数据库、Redis、代理保持单实例） |
| `https` | 校验 TLS 证书、安装换新证书并热重载代理 |
| `inspect` | 服务/健康探针、磁盘水位与证书有效期巡检，支持 `--json` |
| `backup` | 导出 PostgreSQL 自定义格式备份 |
| `restore` | 将备份恢复到新的隔离数据库 |
| `upgrade` | 维护窗口更新：校验备份 → 正向迁移 → 复核 → 重建无状态服务 |
| `rollback` | 停止消费者并切回上一版本应用镜像，不逆迁移 |

## 常用命令

### config / preflight

```sh
scripts/mzs/ops config <环境文件>
scripts/mzs/ops preflight <环境文件>
```

`preflight` 检查的宿主机路径均由环境文件指定：`MZS_PRIVATE_STORAGE_DIR`、`MZS_SECRETS_DIR`、`MZS_TLS_CERT_DIR`（含 `fullchain.pem` / `privkey.pem`，名字可通过 `MZS_TLS_CERT_NAME`、`MZS_TLS_KEY_NAME` 覆盖）。

### migrate

```sh
MZS_CONFIRM_MUTATION=YES scripts/mzs/ops migrate <环境文件> --run
```

迁移只通过一次性迁移服务执行；完成后自动执行 `drift` 复核。迁移失败时停在失败步骤，先查明再决定重试或恢复。

### bootstrap — 首位管理员初始化

```sh
chmod 600 /etc/mzs/admin.pw
MZS_CONFIRM_MUTATION=YES scripts/mzs/ops bootstrap <环境文件> \
  --email admin@example.com --organization 迈智数 --password-file /etc/mzs/admin.pw --run
```

- 仅在数据库为空（无用户且无组织）时允许执行，避免将已有账号静默提权；创建组织、内置角色与菜单，并授予管理员角色。
- 密码经标准输入传给容器内 `mzs_bootstrap_admin`，不出现在命令行、日志或输出中；密码需通过 Django 密码校验器。
- 建议顺序：`migrate --run` → `bootstrap --run` → `deploy --run`。

### deploy

```sh
MZS_CONFIRM_MUTATION=YES MZS_ROLE_MAPPING_VERIFIED=YES MZS_ADMINS_VERIFIED=YES \
  scripts/mzs/ops deploy <环境文件> --run
```

顺序：配置检查 → 启动数据库与 Redis → 一次性迁移 → 发布复核 → 启动应用、worker、调度器、模型检查、导入同步调度器与代理。发布复核会检查每个组织至少一名有效管理员且不存在启用却无权限的成员。

### scale — 扩容/缩容

```sh
MZS_CONFIRM_MUTATION=YES scripts/mzs/ops scale <环境文件> app=3 worker=2 worker-batch=2 --run
```

- 可调整的服务：`app`、`worker`、`worker-interactive`、`worker-batch`、`worker-delivery`、`worker-maintenance`，副本数范围 1–64。
- 不允许调整 `db`、`redis`、`proxy`、`migrate` 等有状态/单例服务。
- 调整 `app` 后脚本会自动重建 `proxy`，使 Nginx 重新解析应用副本地址；扩缩容后执行 `ops inspect --json` 确认所有副本健康。

### https — 证书校验、换新与热重载

```sh
scripts/mzs/ops https <环境文件> --check
MZS_CONFIRM_MUTATION=YES scripts/mzs/ops https <环境文件> \
  --install /path/new/fullchain.pem /path/new/privkey.pem --run
```

- `--check` 校验证书可解析、覆盖 `MZS_PUBLIC_HOST`、与私钥匹配、剩余有效期不少于 `MZS_TLS_MIN_DAYS`（默认 30 天），并检查私钥文件不可被其他用户读取。
- `--install ... --run` 先校验新证书与私钥，备份旧证书为 `.bak.<时间戳>`，以原子替换方式写入 `MZS_TLS_CERT_DIR`（证书 644、私钥 600），然后执行 `nginx -s reload` 热重载代理。
- 续期流程：由外部 ACME/证书发放系统取得新证书 → `ops https --install ... --run` → `ops inspect --json` 确认 `tls_*` 检查通过。

### inspect — 巡检

```sh
scripts/mzs/ops inspect <环境文件> --json
```

检查项：

- 全部常驻服务及全部副本运行状态与健康探针（应用、数据库、Redis、代理、原生 worker、调度器、模型检查、导入同步调度器与四个定开 worker）。
- 宿主机私有存储目录磁盘余量（低于 10% 告警）。
- 配置了 `MZS_TLS_CERT_DIR` 时的证书解析、域名匹配、私钥匹配与剩余有效期检查。

`--json` 失败时输出机器可读结果并以非零退出。队列延迟、备份可读性与推理服务端到端探测仍需结合监控/人工核对。

### backup / restore

```sh
MZS_CONFIRM_MUTATION=YES scripts/mzs/ops backup <环境文件> <不存在的绝对输出目录> --run
MZS_CONFIRM_MUTATION=YES scripts/mzs/ops restore <环境文件> <database.dump> <新数据库名> --run
```

`backup` 只导出 PostgreSQL 自定义格式；同一停写窗口需另存 `uploads` 卷与私有存储目录，保证与数据库同一截点。`restore` 先校验归档再创建新数据库并单事务恢复，拒绝覆盖已有数据库。

### upgrade / rollback

```sh
MZS_CONFIRM_MUTATION=YES MZS_ROLE_MAPPING_VERIFIED=YES MZS_ADMINS_VERIFIED=YES \
  scripts/mzs/ops upgrade <环境文件> <已验证的database.dump> --run

MZS_CONFIRM_MUTATION=YES MZS_ROLE_MAPPING_VERIFIED=YES MZS_ADMINS_VERIFIED=YES \
MZS_ROLLBACK_AUTHZ_VERIFIED=YES \
  scripts/mzs/ops rollback <当前环境文件> <上一版本环境文件> --run
```

- `upgrade` 仅适用于维护窗口：校验备份 → 正向迁移 → 发布复核 → 强制重建无状态服务，不重建数据库与 Redis，不自动回退。
- `rollback` 只把应用镜像摘要切回上一版本并重建 `app` / `proxy`，停止后台消费者且不逆迁移；旧版本必须已验证与新数据库结构、授权、维护门闩兼容。切换后验证通过再人工恢复兼容的消费者。

### 存量成员角色映射

```sh
python3 /label-studio/label_studio/manage.py mzs_role_mapping --dry-run [--organization-id <组织 ID>]
```

仅输出建议清单，不写入授权；管理员需按清单在系统管理中分配角色后再开放生产流量。
