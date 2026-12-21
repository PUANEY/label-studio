import { registerAnalytics } from "@humansignal/core";
registerAnalytics();

// Must import before ./app/App — ESM evaluates imports before module body, and App calls render() at top level.
import "@humansignal/app-common/pages/AccountSettings/hotkeys/bootstrapHotkeys";
import "./mzs/theme/bootstrap";
import "./app/App";
// 品牌 token 必须在 App.prefix.css（tokens）之后加载。
import "./mzs/theme/brand.prefix.css";
import "./utils/service-worker";
import "./utils/state-registry-lso";
