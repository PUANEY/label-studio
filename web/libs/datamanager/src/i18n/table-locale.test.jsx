import { act, render, screen } from "@testing-library/react";
import * as autoSizerModule from "react-virtualized-auto-sizer";
import { DateTimeCell } from "../components/CellViews/DateTimeCell";
import { Table } from "../components/Common/Table/Table";
import { SDKContext } from "../providers/SDKProvider";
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

it.each([
  [false, "Select all rows", "Select Task 42", "选中所有行", "选中任务 42"],
  [true, "Unselect all rows", "Unselect Task 42", "取消选中所有行", "取消选中任务 42"],
])("localizes table selection checkboxes when selected is %s", (selected, allEn, taskEn, allZh, taskZh) => {
  const autoSizer = spyOn(autoSizerModule, "default").mockImplementation(({ children }) =>
    children({ width: 800, height: 500 }),
  );
  try {
    render(
      <SDKContext.Provider value={{ projectId: 1 }}>
        <Table
          view={{ root: { isLabeling: false }, selected: { list: [], all: selected } }}
          selectedItems={{ isAllSelected: selected, isSelected: () => selected }}
          data={[{ id: 42 }]}
          columns={[]}
          hiddenColumns={[]}
          decoration={[]}
          cellViews={{}}
          rowHeight={40}
          total={2}
          isItemLoaded={() => true}
        />
      </SDKContext.Provider>,
    );
    expect(screen.getByRole("checkbox", { name: allEn })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: taskEn })).toBeInTheDocument();
    act(() => setLocale("zh-CN"));
    expect(screen.getByRole("checkbox", { name: allZh })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: taskZh })).toBeInTheDocument();
  } finally {
    act(() => setLocale("en-US"));
    autoSizer.mockRestore();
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
