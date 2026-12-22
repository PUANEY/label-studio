# 本地演示数据：`mzs_seed_demo`

仅用于开发 / 验收组织，不用于生产。它写入现有组织，复用该组织已启用的内置角色，不重建菜单，不修改原有用户或项目。8 位演示成员仅供人员列表和标注署名，没有可用密码或 API token。所有来源文本均为虚构，不含真实患者、客户、手机号或地址。

## 写入目标实例

先确认运行服务的数据库和私有交付目录。8082 当前以 `BASE_DATA_DIR=/private/tmp/ls-ui-data`、`DJANGO_DB=sqlite` 启动，交付目录未单独覆盖。若数据目录或 `MZS_DELIVERY_ROOT` 变化，下面的环境和 `--expect-*` 参数都要随之更新。先备份 SQLite，再从包含迁移和命令的代码执行：

```bash
export DJANGO_DB=sqlite BASE_DATA_DIR=/private/tmp/ls-ui-data
DB="$BASE_DATA_DIR/label_studio.sqlite3"
DELIVERY="$BASE_DATA_DIR/mzs-delivery"
.venv/bin/python label_studio/manage.py migrate mzs 0015_demo_seed --noinput
.venv/bin/python label_studio/manage.py mzs_seed_demo --organization 1 \
  --expect-database "$DB" --expect-delivery-root "$DELIVERY"
```

正常重复执行不造数；命令以 `unchanged` 回报，若文件已过期、丢失或交付被撤回则明确失败，不悄悄重置。演示交付沿用站点的快照和文件保留期（默认 7 天）。需要重建时加 `--reset`：它按组织的台账清理自己创建的记录和私有文件；若有新任务、新标注、新绑定、真实 Job 等外部关联，则拒绝而不是级联删除。不要用 `--reset` 当作清理用户资料的工具。

## 演示链路

- **客服意图**：18 条，10 条已提交、2 条跳过、2 条草稿；9 条离线预测，一些预测与人工判断不同。10 条正式标注归档为 JSON，取其中 5 条做 CSV 抽样复核。
- **合同要素**：16 条全部完成，8 条有预测；四类实体的偏移量来自实际合同段落。导出 16 条 JSON 与 8 条 CSV 抽样。
- **门诊分流**：12 条待标，6 条只有预测；没有正式标注，因此没有交付。
- **模型与任务中心**：3 条模型绑定、4 条目录记录。两条检查是出站策略拒绝演示地址的真实结果；无成功探测或实际推理。预测是明确标记的离线样本，自动预标和自动采纳保持关闭。9 条 Job 只显示终态：7 成功、1 失败、1 取消；过程在审计，Outbox 均关闭，不可重新投递这些演示 Job。
- **交付**：四单都已成功发布，因此每单均可下载正式标注包和 SHA-256 清单；包不吻合、任务尚未提交或只有预测的记录不会作为交付成品。

[8082 已认证 HTTP 与下载核验记录](../acceptance/evidence/demo-seed-8082.json)。当前前端首页使用项目、任务、完成率、存储四张卡；新增的待标、正式标注、模型、交付数均由 `/api/mzs/v1/overview` 按权限返回，本次不改首页卡片。SQLite 上以命令生成可下载的历史交付，现有在线交付 worker 的 PostgreSQL 快照要求不变。
