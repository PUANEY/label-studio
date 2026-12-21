/**
 * 数据管理（DM）的 i18n 接入：注册 DM 文案到共享 locale 运行时，并转出 `t` / `useI18n`。
 * 组件从本模块（或 `@humansignal/core/lib/i18n`）取用，避免反向依赖定开 app。
 */

import { registerStrings } from "@humansignal/core/lib/i18n";
import { dmStrings } from "./strings";

registerStrings(dmStrings);

export { t, useI18n, getLocale, setLocale, subscribeLocale } from "@humansignal/core/lib/i18n";
