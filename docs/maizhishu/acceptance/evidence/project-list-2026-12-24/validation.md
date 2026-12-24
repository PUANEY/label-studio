# Project list verification evidence

Scope covered project-list search, status filtering, progress/status display, and loading, empty, and error states. No project or task records were created or modified.

## Local 8082 read-only check

- Page: http://127.0.0.1:8082/projects
- Screenshot: project-list-evidence.webp, captured with all statuses and the 9-row first page
- GET /api/mzs/v1/projects returned 9 projects.
- API search for MZS-测试标注项目 returned count 1. Clearing search on the page restored all 9 projects.
- API status counts were pending 1, in_progress 4, completed 4. Each result carried total, finished, and status, and visible page values matched those fields. Examples included 0/5 in progress, 1/1 completed, 0/12 pending, and 16/16 completed.
- Read-only page loads with status=pending, status=in_progress, and status=completed displayed 1, 4, and 4 matching rows, respectively. The totals matched the API responses.
- Isolated UI automation exercises selecting each status and returning to all statuses.

## Automated check

- Command: `bun run scripts/run-unit-tests.mjs apps/labelstudio/src/mzs/pages/Projects/ProjectsPages.test.tsx` from web/ in this worktree.
- Result: 31 tests passed. Runner summary: evidence/project-list-test.log.
- Coverage added for title search and clearing, all three statuses, API progress counters, empty results, request error/retry, and accessible loading state.

The worktree had no installed web/node_modules, so the test run temporarily linked the primary checkout's existing dependencies and removed the link after completion.
