import { Button } from "@humansignal/ui";
import { valueToString } from "../../CellViews/StringCell";

/** Keep aggregated result columns compact and offer the full task result on demand. */
export const TaskResultsCell = ({ value, onView, label }) => {
  const content = valueToString(value).replace(/\s+/g, " ").trim();
  if (!content) return <span>—</span>;

  return (
    <div className="dm-results-cell">
      <Button
        className="dm-results-cell__button"
        look="ghost"
        size="smaller"
        aria-label={label}
        onClick={(event) => {
          event.stopPropagation();
          onView();
        }}
      >
        {label}
      </Button>
    </div>
  );
};
