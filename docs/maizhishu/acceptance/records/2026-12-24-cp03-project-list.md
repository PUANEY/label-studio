# CP-03 项目列表专项复核

日期：2026-12-24。范围限于原始考核点 3 的项目列表搜索、状态筛选、进度与状态展示，不涵盖项目设置、创建或危险操作。

## 结论

该列表子项通过。8082 只读页面中，项目搜索可唯一匹配并在清空后恢复全部结果；待标注、进行中、已完成筛选分别显示 1、4、4 个项目。API 的 total、finished、status 与列表进度/状态相符。实测项目数据为 9 个，故未覆盖超过 30 个项目的分页前置条件。没有创建或修改项目、任务。

## 自动化

在任务 worktree 针对 `ProjectsPages.test.tsx` 复跑 31 项测试，0 失败、146 次断言；Biome 单文件检查通过，`git diff --check` 通过。增加的测试覆盖标题搜索/清空、三种状态筛选、API 进度数字、空结果、错误重试和可访问加载状态。

## 证据

- `../evidence/project-list-2026-12-24/project-list.webp`：8082 项目列表只读截图。
- `../evidence/project-list-2026-12-24/validation.md`：搜索、状态与计数核对记录。
- `../evidence/project-list-2026-12-24/test-runner.log`：任务 runner 输出。
- `web/apps/labelstudio/src/mzs/pages/Projects/ProjectsPages.test.tsx`：相关自动化测试。

本结论仅覆盖项目列表子项，不代表 CP-03 整体通过。项目设置应集中为弹窗以及危险操作不再预览影响，另行按用户纠正处理。
