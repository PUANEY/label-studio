# CP-05 模型仓库复核证据（2026-12-24）

范围：原始考核点 5「模型仓库」及 CP-05 验收用例 AC-05-01 ～ AC-05-08。未开始 CP-04、CP-06、CP-07 的核查或变更。

## 1. 环境与边界

- 只读实例：`http://127.0.0.1:8082`，演示管理员 `dev@mzs.local`（现有账号，未改密码/角色）。
- 约束：未新增、编辑、删除、禁用或解绑模型；未绑定项目、未触发推理、未修改项目/任务/标注/交付；未改 PostgreSQL/Redis/18991；未重建或重启 8082 前端构建。
- 基线：`feat/maizhishu@84f96fb59`；代码与测试提交在任务分支 `cindy/quirky-galileo`。
- 前端依赖：Lead 已提供 `web/node_modules -> 主仓 web/node_modules` 临时 symlink；未安装包、未改锁文件。

## 2. 8082 只读核对

数据快照见 [read-only-8082.json](./read-only-8082.json)，页面与弹窗截图为同目录 PNG。

- 页面 `GET /models`：标题「模型仓库 | 迈智数」，表格渲染 6 条模型记录；管理员可见服务地址。
- 模型状态：6 个模型中 1 个启用且已连接（native_v1，耗时 19～33 ms）、3 个启用但连接失败（ls_ml，耗时 0～1 ms）、2 个停用且未检测（ls_ml）；启用的 4 个模型在 11:34 有自动检查时间（本轮未在 8082 触发检查）。
- 项目数量：9 个；`POST /models/5/compatibility`（只读计算，无写入）：
  - project 5：`compatible=true`，建议映射 `{猫: 猫, 椅子: 椅子, 树: 树}`；
  - project 2：`compatible=false`，`UNSUPPORTED_MODALITY`；
  - project 3：`compatible=false`，`UNSUPPORTED_CONTROL_TYPE`；
  - 停用模型 model 4 对 project 5：`compatible=false`，`MODEL_UNAVAILABLE` + `UNSUPPORTED_MODALITY`。
- 新建模型弹窗：包含名称、服务地址、适配器、模型标识、凭证引用字段，打开后取消，未提交。
- 编辑模型弹窗：服务地址回显，凭证字段为空；打开后取消，未保存。
- 绑定到项目弹窗：可打开并取消，未选择项目、未调用绑定写入。
- 8082 当前运行的是旧前端构建，页面仍显示「其他能力」「连接失败」等旧文案/映射；本轮修复已通过隔离组件测试验证，未部署到 8082。
- 现有账号限制：8082 仅能使用演示管理员登录；演示组织中的经理/标注员账号没有可用密码，因此经理/标注员浏览器角色视角未在 8082 实测，由隔离 API/组件测试覆盖。

## 3. 逐项核对结论

| 核对项 | 结论 | 证据 |
|---|---|---|
| 组织范围 / 角色权限 | 通过（自动化） | 模型列表/详情/创建/检查/兼容/绑定均按组织过滤；跨组织 404；管理员可管理，经理可查看/绑定但不可创建/改/删/检查且看不到地址，标注员 403，项目详情中 `model_binding` 为 null。 |
| 模型列表与健康状态 | 部分实测 + 自动化 | 8082 只读确认 6 条记录及已连接/连接失败/停用状态；状态筛选与健康/停用优先级、stale 计算由 Django 测试覆盖；修复了大小写能力映射、模式/运行环境展示与「失联」文案。 |
| 连通测试入口 / 反馈 | 部分实测 + 自动化 | 8082 有刷新图标入口、状态、耗时与检查时间；前端失败通知原先只显示通用失败，已改为带脱敏失败说明；幂等重放与参数校验前不再重复/提前外呼。未在 8082 点击刷新（避免对外探测）。 |
| 绑定 / 解绑代码契约 | 通过（自动化）；写操作阻塞 | 绑定校验同组织、可用性、修订号、XML/能力/标签映射；解绑会关闭启用策略；已绑定不可删 409 MODEL_BOUND；启用策略的触发模式在重新绑定时也校验；8082 未执行绑定/解绑写入。 |
| 图像 / 文本 / 音频 / 视频 / 时序兼容校验 | 通过（自动化 + 8082 只读） | 8082 只读验证图像分类模型对文本项目/合同项目分别返回模态/控件不兼容；单元测试覆盖 image/text/audio/video/timeseries 模态与控件正反例、双语别名与歧义标签。 |
| 不可用 / 禁用模型提示 | 部分实测 + 自动化 | 8082 列表显示「已停用」；兼容接口返回 MODEL_UNAVAILABLE；绑定到项目时不可用模型不预置项目兼容结果，保留已绑定禁用的项目可选中以解绑；策略启用/worker 拒绝运行由测试覆盖。 |
| 凭证保密与地址权限 | 通过（自动化 + 8082 只读） | 8082 编辑弹窗凭证为空；API/UI 仅 models.manage 返回地址；经理搜索不匹配地址；测试验证凭证仅允许环境变量名、Authorization 仅发送到已批准 origin、响应/审计/检查消息不含凭证值或引用名。 |

## 4. 本轮修复的代码缺陷

1. `label_studio/mzs/model_registry/api.py`
   - 创建模型、启动检查的幂等重放在探测前返回原响应；缺少/非法 `Idempotency-Key`、重复模型名、缺失/过期 `If-Match` 在出站探测前拒绝，避免无效请求触发外呼。
   - 项目已有启用预标注策略时，重新绑定按策略触发模式校验模型是否支持对应 batch/interactive 模式，避免清除重新验证标记后留下不可运行策略。
2. `web/.../Models/ModelRegistryPage.tsx`、`i18n/dictionary.ts`、`api/hooks.ts`、`api/keys.ts`、`api/mock/store.ts`
   - 能力标签按大小写不敏感并结合模态显示（文本/音频/视频/时序不再显示「其他能力」或误标「图像分类」）。
   - 列表展示模型模式（批量/交互式）与实际运行环境；「连接失败」文案改为「失联」。
   - 连通测试失败通知展示后端脱敏失败原因。
   - 绑定弹窗预检查各项目兼容性，对不兼容且未绑定该项目置灰并显示原因；已绑定当前模型的项目保持可选以支持解绑；不可用/禁用模型不预检查，避免无法解绑。
   - mock 列表搜索不再让非 `models.manage` 角色通过服务地址匹配。
3. 测试
   - `label_studio/mzs/model_registry/test_model_registry.py`：新增 ls_ml 探测/凭证/健康-only 边界、幂等重放与探测前校验、五类模态兼容、启用策略模式重绑、标注员权限与绑定隐藏等测试，并补充凭证审计断言。
   - `ModelRegistryPage.test.tsx`：补充缺失的 DOM 全局（使原有绑定测试在 bun 环境可运行）、能力大小写/模式/运行环境/失败原因、绑定项目置灰与已绑定可选测试。
   - `api/mock/f3.test.ts`：补充经理按地址搜索不泄漏端点的断言。

## 5. 自动化与静态检查结果

| 命令 | 结果 | 日志 |
|---|---|---|
| `DJANGO_DB=sqlite BASE_DATA_DIR=/tmp/mzs-cp05-test .venv/bin/python -m pytest label_studio/mzs/model_registry/test_model_registry.py -q --disable-warnings` | 25 passed（约 20.6s） | [backend-pytest.log](./backend-pytest.txt) |
| 同上追加 `project_ops/test_project_ops.py` | 34 passed（模型 25 + 项目 9） | [backend-combined-pytest.log](./backend-combined-pytest.txt) |
| 同上运行 `ml/tests/test_mzs_legacy_access.py` | 2 passed | 本轮终端输出 |
| `cd web && NODE_ENV=test TZ=UTC bun test ModelRegistryPage.test.tsx F3Pages.test.tsx api/mock/f3.test.ts api/keys.test.ts` | 28 pass / 0 fail / 132 expect calls（4 个文件） | [frontend-bun-test.log](./frontend-bun-test.txt) |
| 追加 `i18n/index.test.ts`、`ProjectSettingsModal.test.tsx`、`api/mock/store.test.ts`、`ProjectsPages.test.tsx` 回归 | 52 pass / 0 fail / 414 expect calls（4 个文件） | 本轮终端输出 |
| `biome check`（7 个前端变更文件） | 通过，0 错误 | [biome.log](./biome.txt) |
| `git diff --check` | 通过，exit 0 | [diff-check.log](./diff-check.txt) |
| `tsc --noEmit -p apps/labelstudio/tsconfig.app.json` | 阻塞：主仓 node_modules 缺少 `@nx/react` 类型文件（TS6053），非本轮代码错误 | 本轮终端输出 |

## 6. 残余缺口与阻塞

- 共享 8082 禁止模型/绑定/项目写操作，因此 AC-05-01 新建模型与刷新、AC-05-04 实际绑定、AC-05-05 删除拒绝/禁用后新建预标注、AC-05-06 经理页面视角等**端到端写入链路未在 8082 实测**；需要可写的隔离实例与经理/标注员/跨组织账号。
- 缺少可随时启停的 native_v1 与 ls_ml 验收服务，未在 8082 执行停服/恢复/版本切换；AC-05-03 的自动检查失联与恢复由隔离测试和 8082 只读状态覆盖，未做真实停服演练。
- `ls_ml` 当前实现仍只承诺健康检查（模式固定 batch、无模型类别，不可绑定预标注），与管理员手册已标注的实现边界一致；AC-05-02 若要验证 ls_ml 交互模式/预标注需后续实现。
- AC-05-07 的 SAMPLE-40 中英文+歧义实测样本不在 8082 当前数据中；标签映射规则由单元测试覆盖。
- AC-05-08 旧 ML 后端端到端需 SAMPLE-50 旧项目/旧 ML 连接；本轮仅确认 legacy ML 访问测试 2 项通过且 CP-05 改动未触及旧 ML 路由，未做端到端旧项目实测。
- 观察到项目原生 PATCH 修改 `label_config` 后不会立即把 `ProjectModelBinding.requires_revalidation` 置位；但 `config_digest` 不匹配已由 worker gate、策略更新与前端兼容检查拒绝运行。此跨 CP-03/绑定状态问题未在本轮改动，建议后续统一处理。
- 8082 仍运行旧构建；本轮前端修复需 Lead 构建部署后才能在 8082 页面看到。
