# 迈智数品牌验收

在 `feat/maizhishu` 的开发构建上验证。浏览器连到 `127.0.0.1:8092` 的隔离 SQLite 演示库，库中只有合成账号和项目。共享 `8082` 实例保持运行，仍使用先前加载的 Django 模板。全部 11 张截图为 1440 × 900。

- 认证页覆盖 [登录](login.png)、[英文深色登录](login-en-dark.png)、[注册](signup.png)、[找回密码](password-reset.png) 和 [无效重置链接](reset-invalid.png)。重置邮件主题、正文和链接由 Django 内存邮件后端验证。
- [404](error-404.png) 来自真实 HTTP 404。[403](error-403-template.png) 和 [500](error-500-template.png) 由 Django 渲染模板并交给 Chromium，CSS 与 SVG 由隔离实例提供。
- [数据管理](verify-project-enter.png)、[项目设置](settings-config.png) 和 [英文账号设置](verify-account-en.png) 实测标题使用 `迈智数` 后缀。自动回归包含首页跳转、浏览器后退和语言切换。标签页标题由 Playwright 读取，页面截图只包含页面内容。
- `/favicon.ico` 返回 301，目标返回 200，内容与仓库 ICO 一致。模板中的带哈希 ICO 和 16、32、180 像素 PNG 均返回 200。三个 ICO 源文件字节一致。
- Django 181 项及 10 个子测试通过，最终图标尺寸测试复核通过。前端 30 个测试文件通过。Playwright 29 项通过。开发构建通过。Biome 检查通过，有 5 条警告。详见 [浏览器日志](playwright-results.txt)。

## 品牌残留复核

```bash
rg -n 'Label Studio|Labelstudio|HumanSignal|Human Signal|Heidi|opossum|armadillo|AWS Marketplace' \
  label_studio/templates label_studio/users/templates label_studio/core \
  web/apps/labelstudio/src web/libs/app-common/src web/libs/datamanager/src web/libs/editor \
  --glob '!**/static_build/**' --glob '!*.svg' --glob '!*.test.*' --glob '!*.md'
rg -n 'HeidiTips|WorkspacePlaceholder|heidi-tips|AWS Marketplace' \
  web/apps/labelstudio/src label_studio/core/{urls,views}.py
```

保留项包括包名、代码标识、上游文档和 GitHub 引用、真实上游功能限制说明、测试样例，以及当前页面不再挂载的 `HeidiTips` 内容和其旧路由。AWS S3 存储配置是实际功能，继续显示。共享库中的已有用户数据、组织名和项目名保持原值。

`MZS_ACCESS_ENFORCED=true` 的既有路由白名单会对 `GET /password-reset/` 返回 403。本次浏览器验收使用默认的常规演示配置。邮件传输依然需要通过 `FROM_EMAIL` 与邮件后端配置完成。
