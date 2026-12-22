# 迈智数逐页验收 v2

主证据为 Playwright 1440×900 截图；`verify-login.png`、`verify-sidebar-{collapsed,expanded}.png` 和 `verify-editor-sidebar-home.png` 是 1920×1080 补充检查。使用本地 Django 服务和演示账号，登录、注册、重置使用游客状态。旧 `all-routes/` 保留不变。

> **2026-12-22 更新**
> - 本目录的截图和「29 / 29」结果产生于 2026-12-22 01:40，当时库里只有 1 个项目、3 条任务。此后导入了演示数据：8082 现有 4 个项目、49 条任务、4 个模型（离线规则样本，没有真实推理）、4 份交付和 9 个已结束的后台任务（7 成功、1 失败、1 取消），这些数字于 12:35 通过接口核对。截图没有重出，项目列表、交付中心、任务中心等页面的截图与当前数据不一致，重出后替换。
> - `all-routes.mjs` 已在 `bf6662cd7` 中改为从接口读取项目名。12:35 在 8082（当时提供 11:58:50 的前端构建）上复跑，结果为 29 / 29，输出见 [复跑记录](../../records/2026-12-22-local-spot-check/12-all-routes-updated-script-1235.txt)。
> - **「29 / 29」只代表这个脚本的范围**：脚本覆盖导航、弹窗取消、筛选、表单校验等交互，不提交表单、不写数据。它不是 11 项能力点的验收结论，不能扩展为签收，也不能代替 [追溯矩阵](../../traceability-matrix.md) 中各用例的实测和证据归档。

## 页面与证据

| 页面 | 文件 | 检查内容 |
| --- | --- | --- |
| 01 首页 | `01-home.png` | 248px 侧栏、四组导航、统计卡、最近项目和趋势图；底栏吸底，数据量和操作完整。 |
| 02 项目 | `02-projects.png` | 并排筛选、操作列、每页条数与单页禁用状态。 |
| 03 新建项目 | `03-create-project.png`、`create-config.png` | 居中表单、步骤导航、模板和 XML 预览；未提交新项目。 |
| 04 模型 | `04-models.png` | 六列表头与空态；自动化打开并取消新增弹窗。 |
| 05 项目设置 | `05-project-settings.png`、`settings-config.png`、`settings-interface.png`、`settings-danger.png` | 常规双列、真实 XML 及校验、标注界面、危险操作；未执行清理。 |
| 06 智能标注 | `06-prelabel-settings.png` | 模型与触发时机分列，阈值及开关分组，保存栏独立。 |
| 07 批量预标注 | `07-prelabel-trigger.png` | 范围、提示、开始按钮禁用与取消。 |
| 08 交付 | `08-deliveries.png` | 九列表头、状态筛选、刷新和空态。 |
| 09 任务中心 | `09-jobs.png` | 侧面板、状态和类型切换、刷新与关闭。 |
| 10–13 系统管理 | `10-users.png`、`11-roles.png`、`12-permissions.png`、`13-menus.png` | 用户、角色、权限树和菜单；打开、收展与取消，不修改授权。 |
| 14–15 数据与编辑器 | `14-data.png`、`15-editor.png` | 工具条、连续切换快捷筛选、进入标注后不提交返回列表。 |
| 16 账号菜单 | `16-account.png`、`16-theme.png`、`16-language.png` | 账号、主题与语言子菜单。 |
| 账号设置 | `account-profile.png`、`account-hotkeys.png`、`account-email-preferences.png`、`account-membership-info.png`、`account-personal-access-token.png` | 五个子页中文直达，令牌页另测权限晚到；未创建或显示令牌。`verify-account-en.png` 为切换英文后的快捷键页。 |
| 游客 | `login.png`、`signup.png`、`password-reset.png`、`reset-invalid.png` | 从登录页点忘记密码，`/password-reset/` 返回 200；无效链接提供重新申请和返回登录入口。 |
| 错误页 | `error-404.png`、`error-403-template.png`、`error-500-template.png` | 404 是真实 HTTP 响应。403/500 是 Django 正式模板渲染后的浏览器预览，不是人为触发拒绝访问或服务崩溃。主按钮均实测 `rgb(50, 135, 226)`。 |

## 全站交互回归

01:40 的运行：首轮 22/29，最终 **29/29**，逐项输出见 `playwright-results.txt`。访客找回密码、登录作为前置检查，不另计数。检测到页面未捕获异常或断言失败时脚本非零退出。

- 首轮常规及快速返回首页两项失败：隐藏的预览层拦截点击。修复后从项目列表单击“进入项目”再单击“首页”，见 `verify-project-enter.png` 和 `verify-project-home.png`。额外连续三轮快速返回暴露了视图已销毁后仍异步保存的问题，已补生命周期检查和单测。
- 项目设置 XML 校验失败：摘要没有可编辑配置，改为补取原生项目详情。取消未保存切换后保留输入。
- 快捷筛选、预标注取消、进入编辑器三项失败：固定时间锁吞掉恢复全部的点击，导致筛选残留。现在按实际视图派生状态。
- 个人访问令牌直达失败：权限返回前过早重定向。现在等待权限，自动化额外将真实用户接口延迟 750ms 后放行，核对 URL、标题和可用按钮。
- 快捷键页中英文往返检查动作、分组、描述和作用范围的当前选项；自定义描述不翻译。全局运行时错误弹窗由 ErrorBoundary / ErrorDialog 组件测试覆盖。

### 复跑

在仓库根目录执行 `node docs/maizhishu/acceptance/all-routes.mjs`。仅限可重置的本地中文演示环境：管理员、项目 1 和含「示例文本 1」的未标注任务、未启用预标注、无现存个人令牌。脚本切换语言后恢复中文，修改后恢复任务快捷筛选。一次仅启动一个浏览器和页面，`finally` 关闭浏览器。

- `MZS_EMAIL`、`MZS_PASSWORD` 由运行环境提供，不写入仓库。
- `MZS_URL` 默认 `http://127.0.0.1:8082`；`PLAYWRIGHT_MODULE` 默认 `playwright-core`，也可指定模块绝对路径；`CHROMIUM_PATH` 可指定 Chromium 可执行文件。
- `MZS_OUTPUT` 指定截图输出目录，默认 `mzs-results`。脚本仅生成关键路径证据，不覆盖全部逐页截图。

### 验证范围

前端分组运行：MZS 75 项、账号设置 161 项、数据管理与编辑器及全局错误 103 项。Django 的 manifest、静态文件、模板、URL、服务端翻译和中间件共 93 项。`bun run build:dev` 成功，8082 确认加载新 bundle。变更前端源码和复跑脚本共 55 个文件通过 Biome。

Django 使用内存邮箱测试可用账号的重置邮件、确认链接及非适用邮箱的一致回执；未发真实邮件。部署需配置公开站点地址和可投递的邮件后端，缺少地址或使用默认 dummy 后端时提示暂不可用。截图生成时（01:40）库里只有一个项目、三条任务，没有模型、交付和后台任务；当前数据见文首的更新说明。未覆盖多页翻页、模型编辑、实际预标注、正式标注提交或破坏性写操作。
