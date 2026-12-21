import { strictEqual } from "node:assert";
import { getLocale, setLocale, t } from "@humansignal/core/lib/i18n";
import source from "../../../../../docs/maizhishu/i18n/ui-strings.zh-en.json";
import "./index";

it("registers every editor string in both locales", () => {
  const initial = getLocale();
  try {
    for (const [group, strings] of Object.entries(source)) {
      if (!group.startsWith("editor.")) continue;
      for (const [key, entry] of Object.entries(strings)) {
        setLocale("zh-CN");
        strictEqual(t(`${group}.${key}`), entry.zh);
        setLocale("en-US");
        strictEqual(t(`${group}.${key}`), entry.en);
      }
    }
  } finally {
    setLocale(initial);
  }
});
