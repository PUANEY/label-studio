import { FilterDropdown } from "../FilterDropdown";
import { t } from "../../../i18n";

export const Common = [
  {
    key: "empty",
    get label() {
      return t("dm.filters.op_is_empty");
    },
    input: (props) => (
      <FilterDropdown
        value={props.value ?? false}
        onChange={(value) => props.onChange(value)}
        items={[
          { value: true, label: "yes" },
          { value: false, label: "no" },
        ]}
        disabled={props.disabled}
        readOnly={props.readOnly}
      />
    ),
  },
];
