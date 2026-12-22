# 侧边栏层级与项目设置页修复证据

日期：2026-12-22

环境：`http://127.0.0.1:8082`，已认证用户 `dev@mzs.local`，视口 1440×900。

## 截图

| 文件 | 内容 |
| --- | --- |
| `sidebar-expanded.png` | 侧边栏展开，系统管理父目录展开，二级菜单明显缩进 |
| `sidebar-collapsed.png` | 侧边栏收起，图标居中且当前页高亮 |
| `project-settings.png` | `/projects/1/settings` 独立中文项目设置页（常规） |
| `project-settings-config.png` | 标注配置标签页 |
| `project-settings-danger.png` | 危险操作标签页 |

## 验证结果

- 403 / 500 错误页保留「模板预览」标注。页面截图记录仅用于核对模板样式。

- `playwright-results.txt`：全站交互回归 29/29 通过。
- 页面断言：侧栏一级按钮左内边距 16px、二级菜单 44px；父目录 `aria-expanded` 可切换；当前页 `aria-current="page"` 且高亮；展开/收起均无横向溢出。
- 设置页断言：URL 保持 `/projects/1/settings`；五个中文标签页齐全；不再出现原生 `General Settings`、`AWS Marketplace`、`Labeling Interface`。
