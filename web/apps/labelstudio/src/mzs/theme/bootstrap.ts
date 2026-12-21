/**
 * 渲染前的主题/语言快照应用（副作用模块）。
 * 必须在 `./app/App` 之前 import：App 在模块顶层 render()，ESM 会先求值这里的 import。
 */

import "../i18n";
import { bootstrapTheme } from "./index";

bootstrapTheme();
