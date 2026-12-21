import { observer } from "mobx-react";
import { FilterInput } from "../FilterInput";
import { ListInput } from "./ListInput";
import { t } from "../../../i18n";

const BaseInput = observer(({ value, onChange, placeholder, disabled, readOnly }) => {
  return (
    <FilterInput
      type="text"
      value={value}
      onChange={onChange}
      placeholder={placeholder}
      disabled={disabled}
      readOnly={readOnly}
    />
  );
});

export const StringFilter = [
  {
    key: "contains",
    get label() {
      return t("dm.filters.op_contains");
    },
    valueType: "single",
    input: (props) => <BaseInput {...props} />,
  },
  {
    key: "not_contains",
    get label() {
      return t("dm.filters.op_not_contains");
    },
    valueType: "single",
    input: (props) => <BaseInput {...props} />,
  },
  {
    key: "regex",
    label: "regex",
    valueType: "single",
    input: (props) => <BaseInput {...props} />,
  },
  {
    key: "equal",
    get label() {
      return t("dm.filters.op_equal");
    },
    valueType: "single",
    input: (props) => <BaseInput {...props} />,
  },
  {
    key: "not_equal",
    get label() {
      return t("dm.filters.op_not_equal");
    },
    valueType: "single",
    input: (props) => <BaseInput {...props} />,
  },
  // BROS-1203 — list membership. Gated per-column in FilterOperation.jsx.
  {
    key: "in_list",
    get label() {
      return t("dm.filters.op_is_any_of");
    },
    valueType: "list",
    input: (props) => <ListInput {...props} type="string" />,
  },
  {
    key: "not_in_list",
    get label() {
      return t("dm.filters.op_is_none_of");
    },
    valueType: "list",
    input: (props) => <ListInput {...props} type="string" />,
  },
];
