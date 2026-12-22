import { format, isValid } from "date-fns";
import { useI18n } from "../../i18n";

export const dateTimeFormat = "MMM dd yyyy, HH:mm:ss";

export const DateTimeCell = (column) => {
  const { isZh } = useI18n();
  const date = new Date(column.value);
  const pattern = isZh ? "yyyy年M月d日 HH:mm:ss" : dateTimeFormat;

  return column.value ? <div style={{ whiteSpace: "nowrap" }}>{isValid(date) ? format(date, pattern) : ""}</div> : "";
};

DateTimeCell.displayType = false;
