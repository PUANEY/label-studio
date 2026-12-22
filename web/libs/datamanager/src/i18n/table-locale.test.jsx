import { act, render, screen } from "@testing-library/react";
import { DateTimeCell } from "../components/CellViews/DateTimeCell";
import { columnHelp, columnTitle } from "./columns";
import { setLocale } from "./index";

it("switches table dates live between Chinese and English and leaves invalid values blank", () => {
  try {
    const { container, rerender } = render(<DateTimeCell value={new Date(2026, 11, 22, 9, 30)} />);
    expect(screen.getByText("Dec 22 2026, 09:30:00")).toBeInTheDocument();
    act(() => setLocale("zh-CN"));
    expect(screen.getByText("2026年12月22日 09:30:00")).toBeInTheDocument();
    act(() => setLocale("en-US"));
    expect(screen.getByText("Dec 22 2026, 09:30:00")).toBeInTheDocument();
    rerender(<DateTimeCell value="invalid" />);
    expect(container).not.toHaveTextContent(/\S/);
  } finally {
    act(() => setLocale("en-US"));
  }
});

it("translates built-in column titles and help without touching task data keys or API metadata", () => {
  const completed = Object.freeze({
    id: "tasks:completed_at",
    title: "Completed",
    help: "Latest annotation time, set once the task has all required annotations",
  });
  try {
    setLocale("zh-CN");
    expect(columnTitle(completed)).toBe("完成时间");
    expect(columnHelp(completed)).toBe("任务达到所需标注数量后的最近标注时间");
    expect(columnTitle({ id: "tasks:annotators", title: "Annotated by" })).toBe("标注者");
    expect(columnTitle({ id: "tasks:id", title: "ID" })).toBe("ID");
    expect(columnTitle({ id: "tasks:data.text", title: "text" })).toBe("text");
    expect(columnTitle({ id: "tasks:data.completed_at", title: "Completed" })).toBe("Completed");
    expect(completed.id).toBe("tasks:completed_at");
    setLocale("en-US");
    expect(columnTitle(completed)).toBe(completed.title);
    expect(columnHelp(completed)).toBe(completed.help);
  } finally {
    setLocale("en-US");
  }
});
