import { useLayoutEffect } from "react";
import { subscribeLocale, t, useI18n } from "../i18n";
import { htmlEscape } from "./html";

const URL_CORS_DOCS = "https://labelstud.io/guide/storage.html#Troubleshoot-CORS-and-access-problems";
const URL_TAGS_DOCS = "https://labelstud.io/tags";

const defaultKeys = ["DONE", "NO_COMP_LEFT", "NO_NEXT_TASK", "NO_ACCESS", "CONFIRM_TO_DELETE_ALL_REGIONS"];

// Both SDK environments spread Messages into a per-store object. Only update inherited copy.
export function useEditorMessages({ messages, messageOverrides }) {
  useLayoutEffect(() => {
    if (!messages) return;
    const keys = defaultKeys.filter((key) => !Object.hasOwn(messageOverrides ?? {}, key));
    const update = () => {
      for (const key of keys) messages[key] = t(`editor.messages.${key}`);
    };
    update();
    return subscribeLocale(update);
  }, [messages, messageOverrides]);
}

const validationMessage =
  (key) =>
  ({ modelName, field, value, validType }) =>
    t(key, {
      modelName: htmlEscape(modelName),
      field: htmlEscape(field),
      value: htmlEscape(value),
      validType: htmlEscape(Array.isArray(validType) ? validType.join(", ") : validType),
    });

function AudioError({ attr, url, error }) {
  const { t } = useI18n();
  const [before, after] = t("editor.messages.audio").split("{attr}");
  return (
    <div data-testid="error:audio">
      <p>
        {before}
        <code>{attr}</code>
        {after}
      </p>
      <p>
        {t("editor.messages.technical")}
        {error}
      </p>
      <p>URL: {url}</p>
    </div>
  );
}

const urlError = (attr) => t("editor.messages.url_error", { attr: htmlEscape(attr) });
const urlLink = (url) =>
  `<code><a href="${htmlEscape(url)}" target="_blank" rel="noreferrer">${htmlEscape(url)}</a></code>`;
const corsHelp = () =>
  `<a href="${URL_CORS_DOCS}" target="_blank" rel="noreferrer">${t("editor.sidepanels.learn_more")}</a>`;

const Messages = {
  ERR_REQUIRED: validationMessage("editor.messages.required"),
  ERR_UNKNOWN_TAG: validationMessage("editor.messages.unknown_tag"),
  ERR_TAG_NOT_FOUND: validationMessage("editor.messages.missing_tag"),
  ERR_TAG_UNSUPPORTED: validationMessage("editor.messages.unsupported_tag"),
  ERR_PARENT_TAG_UNEXPECTED: validationMessage("editor.messages.parent_tag"),
  ERR_BAD_TYPE: validationMessage("editor.messages.bad_type"),
  ERR_INTERNAL: validationMessage("editor.messages.internal"),
  ERR_GENERAL: ({ value }) => value,
  URL_CORS_DOCS,
  URL_TAGS_DOCS,

  ERR_LOADING_AUDIO: (props) => <AudioError {...props} />,

  ERR_LOADING_S3({ attr, url }) {
    return `<div>
      <p>${urlError(attr)} ${t("editor.messages.s3")}</p>
      <p>URL: ${urlLink(url)}</p>
    </div>`;
  },

  ERR_LOADING_CORS({ attr, url }) {
    return `<div>
      <p>${urlError(attr)} ${t("editor.messages.cors")} ${corsHelp()}</p>
      <p>${t("editor.messages.check")}</p>
      <ul>
        <li>${t("editor.messages.valid_url")}</li>
        <li>${t("editor.messages.network")}</li>
      </ul>
      <p>URL: ${urlLink(url)}</p>
    </div>`;
  },

  ERR_LOADING_HTTP({ attr, url, error }) {
    return `<div data-testid="error:http">
      <p>${urlError(attr)}</p>
      <p>${t("editor.messages.check")}</p>
      <ul>
        <li>${t("editor.messages.valid_url")}</li>
        <li>${t("editor.messages.scheme")}</li>
        <li>${t("editor.messages.check_cors")} ${corsHelp()}</li>
      </ul>
      <p>${t("editor.messages.technical")}<code>${htmlEscape(error)}</code><br />URL: ${urlLink(url)}</p>
    </div>`;
  },
};

for (const key of defaultKeys) {
  Object.defineProperty(Messages, key, { enumerable: true, get: () => t(`editor.messages.${key}`) });
}

export default Messages;
