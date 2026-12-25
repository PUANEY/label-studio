import { fireEvent, render, screen } from "@testing-library/react";
import { TaskResultsCell } from "./TaskResultsCell";

it("keeps long aggregated results compact and opens the full result on request", () => {
  const value = JSON.stringify([{ value: { choices: ["猫"] }, note: "x".repeat(180) }]);
  const onView = mock();
  const { container } = render(<TaskResultsCell value={value} label="查看完整结果" onView={onView} />);

  expect(container.querySelector(".dm-results-cell__preview")).toBeNull();
  expect(container.querySelector(".dm-results-cell__button")?.textContent).toBe("查看完整结果");
  expect(container.querySelector(".dm-results-cell")?.getAttribute("title")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "查看完整结果" }));
  expect(onView).toHaveBeenCalledTimes(1);
});
