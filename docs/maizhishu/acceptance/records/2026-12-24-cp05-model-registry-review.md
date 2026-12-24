# CP-05 模型仓库专项复核

日期：2026-12-24。范围限于原始考核点 5「模型仓库」及 CP-05 用例 AC-05-01 ～ AC-05-08；未开始 CP-04、CP-06、CP-07。

## 结论

CP-05 **部分通过**。组织级模型接入/列表/健康状态、连通测试入口与失败反馈、绑定/解绑契约、五类模态兼容校验、凭证与地址保护已有实现，并在 8082 只读核查与隔离自动化中验证了核心分支；本轮发现并修复了幂等重放外呼、无效写入提前外呼、启用策略模式重绑校验、能力标签大小写/模态映射、模式与运行环境展示、失败原因提示、不兼容项目置灰等问题。受共享环境只读限制，模型/绑定写入与停服演练未在 8082 实测，完整签收需可写隔离环境、双适配器验收服务和多角色账号。

## 变更

- 后端：`label_studio/mzs/model_registry/api.py`、`test_model_registry.py`。
- 前端：`ModelRegistryPage.tsx`、`ModelRegistryPage.test.tsx`、`api/hooks.ts`、`api/keys.ts`、`i18n/dictionary.ts`、`api/mock/store.ts`、`api/mock/f3.test.ts`。

## 自动化与检查

- Django：`test_model_registry.py` 25 passed；与 `test_project_ops.py` 合计 34 passed；`ml/tests/test_mzs_legacy_access.py` 2 passed。
- 前端：CP-05 定向 4 个文件 28 pass / 0 fail / 132 expect calls；相关回归 4 个文件 52 pass / 0 fail / 414 expect calls。
- Biome 检查 7 个变更前端文件通过；`git diff --check` 通过。
- 8082 只读证据、逐项核对与残余缺口见 [CP-05 复核证据](../evidence/cp05-model-registry-2026-12-24/validation.md)。
