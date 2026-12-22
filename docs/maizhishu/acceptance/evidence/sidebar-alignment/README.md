# 侧栏一级图标对齐证据

## 截图

| 文件 | 内容 |
| --- | --- |
| `sidebar-expanded.png` | 侧栏展开，首页与四个目录的图标在同一条纵线上，二级菜单缩进 |
| `sidebar-collapsed.png` | 侧栏收起，图标居中 |

两张截图随提交 `30b53d154`（对齐侧栏一级图标）入库，由 [`../sidebar-alignment.mjs`](../sidebar-alignment.mjs) 生成。

## 环境说明

截图里的首页是空库状态（0 个项目），右上角账号也不是 `dev@mzs.local`，说明截图不是在 8082 的演示库上截的。截图没有记录实例地址和构建时间；以后补充证据时请写明这两项。

## 2026-12-22 在 8082 上的两次复跑

两次都使用同一脚本，连接 `http://127.0.0.1:8082`（账号 `dev@mzs.local`，视口 1440 × 900）。

| 时间 | 8082 提供的前端构建 | 结果 | 输出 |
| --- | --- | --- | --- |
| 11:30 | 11:12:34 生成，早于 `30b53d154` 入库 | **未通过**：首页图标 x=22，四个目录图标 x=31 | [10a-sidebar-alignment-1130-old-build.txt](../../records/2026-12-22-local-spot-check/10a-sidebar-alignment-1130-old-build.txt) |
| 12:00 | 11:58:50 生成 | **通过**：五个图标都在 x=22，收起态居中 | [10b-sidebar-alignment-1200-rebuilt.txt](../../records/2026-12-22-local-spot-check/10b-sidebar-alignment-1200-rebuilt.txt) |

第一次失败的原因不在源码：当时的构建产物 `web/dist/apps/labelstudio/style-*.css` 里没有 `30b53d154` 新增的两条规则（`.mzs-sidebar-group > button.mzs-nav-item` 和 `… > span`）。重新构建后规则已在产物中，复跑通过。12:00 在 8082 上截的展开、收起截图见 [本地抽查记录](../../records/2026-12-22-local-spot-check.md) 的证据清单。

以后每次改动侧栏样式后，都要重新构建前端，并在交付实例上复跑一次脚本，把输出和截图补到本目录。

## 复跑方法

在仓库根目录执行，只读，不改数据：

```bash
MZS_EMAIL=<管理员邮箱> MZS_PASSWORD=<密码> \
CHROMIUM_PATH=<Chromium 可执行文件> \
MZS_URL=http://127.0.0.1:8082 MZS_OUTPUT=<输出目录> \
node docs/maizhishu/acceptance/sidebar-alignment.mjs
```

`PLAYWRIGHT_MODULE` 默认 `playwright-core`；如果本机没有把模块装在仓库里，指向 `playwright-core/index.mjs` 的绝对路径即可。
