# Task center verification evidence (CP-09)

Date: 2026-12-24
Scope: original assessment point 9 only (global task center). No other assessment point started.

## Local 8082 read-only check

- Page: `http://127.0.0.1:8082/` and `http://127.0.0.1:8082/tasks`, signed-in demo account.
- Task-center trigger opened the panel with title 任务进度中心, 清理已完成任务 and 刷新 controls, status filters (全部 / 进行中 / 已暂停 / 已完成 / 已终止 / 失败) and kind filters (全部类型 / 预标注 / 交付 / 维护).
- `GET /api/mzs/v1/jobs` returned `{count: 0, results: []}`. Read-only queries by kind (`prelabel`, `delivery`, `maintenance`) and by state (`succeeded`, `failed`, `partial_failed`, `running`, `queued`) also all returned count 0.
- Switching the visible status/kind controls and pressing 刷新 kept the empty state 当前没有运行中的后台任务。No error banner appeared.
- Because this account has no visible jobs, no task cards or result links were present to inspect live. No pause/resume/cancel/retry/cleanup action was clicked; no task, demo data, PostgreSQL, Redis, or 18991 was modified.

## Automated verification

- Command: `bun test apps/labelstudio/src/mzs/components/TaskCenter/TaskCenterPanel.test.tsx apps/labelstudio/src/mzs/api/mock/f3.test.ts apps/labelstudio/src/mzs/pages/F3Pages.test.tsx apps/labelstudio/src/mzs/pages/System/SystemPages.test.tsx apps/labelstudio/src/mzs/shell/MzsShell.test.tsx` from `web/`.
- Result: 42 passed, 0 failed, 208 expect() calls across 5 files. Raw tail: `test-runner.txt`.
- Biome check on the three changed source/test files passed; `git diff --check` passed.
- Isolated mock coverage includes every documented task state (queued, running, pausing, canceling grouped under active; paused; succeeded; canceled; failed and partial_failed), task kinds (prelabel, delivery, maintenance), state/kind filters, allowed-action rendering, expired delivery snapshot without retry, delivery without pause/resume, succeeded without retry, result links and permission gating, jobs.view denial, and project-name/title navigation.

## Defects fixed in CP-09 scope

1. Task cards rendered only `#<project_id>` instead of the project name and prelabel task names were not links, while CP-09 AC-09-01/AC-09-04 and the S09/user-guide flow expect project context and clicking the prelabel task name to open project data. Cards now resolve project names from the visible project list when the role has `projects.view`, link the project label to `/projects/:id/data` only when the project is available, and link prelabel task titles to the validated result route. Missing project data or missing `projects.view` falls back to a non-clickable `#id`.
2. Project/task result links were gated by `tasks.view`, but the destination project data page requires `projects.view`. Links now follow `projects.view` (delivery links still follow `deliveries.view`), avoiding dead links for tasks.view-only roles and restoring links for projects.view roles.

## Not covered by live 8082 observation

- Live card rendering, progress percentages/item counts, result-link navigation, and cleanup user isolation because the current 8082 account sees zero jobs.
- Account A logout / account B login stale-data check (AC-09-06) could not be exercised without touching the demo session/data.
- Worker/Redis outage recovery (AC-09-07) was not exercised; shared services were left untouched. Existing backend job tests were reviewed by code only, not run against shared services.
