# 迈智数 × Label Studio 定开文档

本目录是迈智数定开版 Label Studio 的交付文档：操作手册、管理员手册、运维手册、接口契约、验收清单与当前功能界面截图。功能以仓库当前实现和 `scripts/mzs/ops` 运维入口为准。

| 目录 / 文件 | 读者 | 内容 |
|---|---|---|
| [user-guide/](./user-guide/README.md) | 标注员、项目经理、所有登录用户 | 登录与全局体验、首页、项目、标注工作台、智能预标注、任务中心、术语表 |
| [admin-guide/](./admin-guide/README.md) | 组织管理员、模型/交付管理员 | 角色权限、用户/角色/菜单管理、模型仓库、推理服务接入、交付中心、格式与模型支持表 |
| [operations/](./operations/README.md) | 运维、实施工程师 | 部署拓扑、环境与容量、运维脚本手册、备份恢复与回滚、故障排查、安全基线 |
| [contracts/](./contracts/README.md) | 开发、QA | OpenAPI、Job 状态与错误码、权限码与访问矩阵、截图场景与样本契约 |
| [acceptance/](./acceptance/README.md) | 验收负责人、QA | 11 项能力点验收用例与样本要求 |
| [screenshots/](./screenshots/) | 验收、交付 | 按客户需求对照采集的 16 张当前功能界面截图 |

## 能力点与文档

| 能力点 | 名称 | 主要文档 | 截图 |
|---|---|---|---|
| CP-01 | UI 风格统一与全局体验 | [user-guide/01](./user-guide/01-login-and-global-experience.md) | S16 `16-account-theme-language.png` |
| CP-02 | 首页概览 | [user-guide/02](./user-guide/02-home-overview.md) | S01 `01-home.png` |
| CP-03 | 项目管理流程重塑 | [user-guide/03](./user-guide/03-project-management.md) | S02/S03/S05 |
| CP-04 | 标注工作台交互优化 | [user-guide/04](./user-guide/04-annotation-workbench.md) | S14/S15 |
| CP-05 | 模型仓库 | [admin-guide/03](./admin-guide/03-model-registry.md) | S04 `04-models.png` |
| CP-06 | 智能预标注 | [user-guide/05](./user-guide/05-intelligent-prelabel.md) | S06/S07 |
| CP-07 | 独立 ML 推理模块 | [admin-guide/04](./admin-guide/04-inference-service.md) | 无截图（服务接口与部署见运维手册） |
| CP-08 | 数据集交付中心 | [admin-guide/05](./admin-guide/05-delivery-center.md) | S08 `08-delivery-center.png` |
| CP-09 | 全局任务中心 | [user-guide/06](./user-guide/06-task-center.md) | S09 `09-task-center.png` |
| CP-10 | 系统管理与权限 | [admin-guide/02](./admin-guide/02-system-management.md) | S10–S13 |
| CP-11 | 运维与安全 | [operations/](./operations/README.md) | 无截图（运维脚本与文档） |

## 当前交付口径

- 本地实现与自动化验证完成；客户环境及生产签收按现场条件另行执行。
- 自动采纳默认关闭；纯预测不计入完成率；显式开启自动采纳后正式生成的标注按任务既有规则计入。
- 交付默认只导出正式标注；GPU、信创硬件和容量参数按客户现场环境确认（`Q-03`）。
- 界面语言不翻译用户标签、任务数据与模型输出。
