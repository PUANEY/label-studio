# W0 接口与 QA 合同

依据上级《架构与交付》§4–7 和已确认的默认口径。生产采用 `org`，角色的动作权限与对象归属分别核对。Mock 默认 `org`，保留 `project`、`task` 作为测试模拟场景。

## 冻结口径

- **项目与角色**。同组织有效成员有 `projects.view` 即可查看本组织项目，数据标注员仅写本人标注。内置角色为管理员 `admin`、任务管理员 `manager`、数据标注员 `annotator`。上线前按权限表输出存量映射 dry-run，未映射或无角色的成员权限为空。[授权矩阵](access-matrix.md)
- **AI 与交付**。自动采纳默认关闭。纯预测及尚未转为正式标注的 AI 结果不计完成率。人工确认或显式启用自动采纳后生成的正式标注，按任务既有完成规则计入。交付默认只导正式标注，含人工确认或已正式采纳的 AI 标注。`ASR_MANIFEST` 省略 `include_media` 时默认包含音频，仍支持显式传开关，格式组合由能力接口校验。
- **推理与容量**。端到端先用 ONNX Runtime CPU 参考配置。独立推理服务保留 runtime adapter，GPU 和国产化在拿到客户硬件清单后实测签收。启动默认值可配置，任务选择每批最多 10,000 个 ID、每推理批 16 条、每项目 1 个并发批量预标注任务。保留期可配置，具体天数由目标环境确定。

| 文件 | 用途 |
|---|---|
| [openapi.yaml](openapi.yaml) | §4 的 OpenAPI 3.1 平台 API，含逐操作权限码、请求、分页和响应 |
| [jobs-and-errors.md](jobs-and-errors.md) | Job 状态、动作、重试及稳定错误码 |
| [permissions.yaml](permissions.yaml)、[access-matrix.md](access-matrix.md) | 权限码、四类角色、原生入口与 DM 动作映射 |
| [scenes.md](scenes.md) | 16 个源截图文件和前端验收路径 |
| [fixtures.yaml](fixtures.yaml)、[mock.py](mock.py) | 固定样本和可切换角色/范围的响应生成器 |
| [validate.py](validate.py) | OpenAPI、样本、权限、截图及交付文件验证 |

## 菜单保护与首次语言

菜单管理响应以只读字段 `system` 标识内置节点。前端据此禁用删除和停用操作。服务端在校验组织及操作权限后拦截内置节点的删除和停用，返回 `409 SYSTEM_MENU_PROTECTED`。菜单管理权限不解除此限制。

首次打开且没有本地语言快照时，界面默认使用 `zh-CN`。账户偏好加载后按保存值对齐，PATCH 省略 `locale` 时保留现有值。

## 生成前端样本

安装 `PyYAML` 后，从仓库根目录运行。把 stdout 保存到测试 runner 的输出目录，或直接用管道读入。

```sh
python -B docs/maizhishu/contracts/mock.py --scope org --role manager
python -B docs/maizhishu/contracts/mock.py --scope project --role annotator
python -B docs/maizhishu/contracts/mock.py --scope task --role no_role
python -B docs/maizhishu/contracts/mock.py --scope org --role admin --example delivery_retry_expired
```

默认输出是以完整 API 路径为键的 GET 响应对象，值为 HTTP 200 JSON。用现有请求拦截器按 `pathname` 查找。`/jobs?kind=maintenance` 有单独响应键。POST 等场景由 `--example` 输出 `{operation,status,body}`，在测试中用对应 operationId 回放。示例回放是固定场景，切换角色、范围或命令结果时重新加载 base 或替换指定响应，例如受理回放后用返回 Job 覆盖列表中的该行。由前端测试的拦截器补充请求断言和状态更新。

集合中的 `results` 是当前可见基集。测试筛选时先匹配 `q`、`status`、`project_id`、`adapter`、`format` 或重复的 `state`，再分页，`count` 取筛选后的总数。模型 `status=disabled` 优先判断 `enabled=false`。无业务角色直接请求集合时，测试返回 `403 PERMISSION_DENIED`。调用者有动作权限但对象缺失或越界时返回 `404 NOT_FOUND`。这两种 HTTP 错误由拦截器按字典构造。`--example` 用于独立响应回放，角色与范围影响 GET 数据和文件授权选择。

管理员的 base 输出包含 `/system/users`、`/system/roles` 及对应详情。`--example` 支持 `list_members`、`list_roles`、`create_member`、`update_member`、`revoke_member`、`create_role`、`update_role`、`delete_role` 和 `replace_role_permissions`。删除与撤销的 `204` 回放以 `body: null` 表示空响应，拦截器应发送无正文响应。各写入样本从同一份初始数据独立回放。

## QA 对照

| 检查 | 固定预期 |
|---|---|
| 经理 `org`、`project`、`task` | 项目数依次 3、2、2，任务完成/总数依次 2/9、2/9、1/3。跨组织 #201 始终隐藏。`task` 只显示完整覆盖的 Job 范围。 |
| 首页及项目 | 14 个 UTC 日期含零，空间未知用 `null`。`overview_empty` 验证完成率 `null`。组织范围下 #101 为 0/7、进行中，#102 已完成，#103 无任务、待开始。 |
| 模型与预标注 | 管理员看健康/失效和端点，经理可查看/绑定且端点字段缺失。`preview_default` 有 7 未标，6 条无预测。`model_revision_changed` 和 `m1_enable_rejected` 验证失败分支。 |
| Job 和交付 | `PL-011` 待派发，`PL-012` 部分失败，`PL-013` 暂停。`DL-021` 已发布，`DL-022` 过期且无 retry。维护 `MT-031` 只在显式筛选中出现。 |
| 四类账号菜单 | 管理员见系统目录，经理见模型和交付，无接入模型按钮，标注员仅首页与项目，无角色返回空菜单及权限列表。 |

同一套样本可输出可验证的 ZIP 和 UTF-8 清单。`--file` 输出原始字节，可交给拦截器作为下载响应，文件路径、字节数及校验值从交付详情读取。

```sh
python -B docs/maizhishu/contracts/mock.py --scope org --role manager --file package | shasum -a 256
python -B docs/maizhishu/contracts/mock.py --scope org --role manager --file manifest | python -m json.tool
```

## 验证静态文件

在独立 Python 环境安装 `openapi-spec-validator==0.7.2`，它会带上 YAML 和 JSON Schema 依赖。从仓库根目录执行以下命令。可用 `--screenshots` 指向原始 `screenshots/` 目录，校对文件名全集。

```sh
python -B docs/maizhishu/contracts/validate.py
python -B docs/maizhishu/contracts/validate.py --screenshots '/Users/a111/Downloads/迈智数开发内容(1)/screenshots'
```
