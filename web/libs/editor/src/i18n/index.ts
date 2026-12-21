import { registerStrings } from "@humansignal/core/lib/i18n";
import { controlStrings } from "./control-strings";
import { messageStrings } from "./message-strings";
import { panelExtras } from "./panel-extras";
import { editorStrings } from "./strings";

registerStrings(editorStrings);
registerStrings(controlStrings);
registerStrings(messageStrings);
registerStrings(panelExtras);

export { getLocale, setLocale, subscribeLocale, t, useI18n } from "@humansignal/core/lib/i18n";
