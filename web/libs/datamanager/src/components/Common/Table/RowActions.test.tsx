import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { RowActions } from "./RowActions";

it("only deletes the confirmed task, then reloads the current view", async () => {
  const api = { deleteTask: mock(async () => ({ status: 204 })) };
  const view = { root: { SDK: { hasInterface: () => true } }, reload: mock() };
  render(<RowActions taskId={48} view={view} api={api} />);
  fireEvent.click(screen.getByTestId("mzs-row-delete-48"));
  fireEvent.click(screen.getByTestId("mzs-row-delete-cancel-48"));
  expect(api.deleteTask).not.toHaveBeenCalled();
  fireEvent.click(screen.getByTestId("mzs-row-delete-48"));
  fireEvent.click(screen.getByTestId("mzs-row-delete-confirm-48"));
  await waitFor(() => expect(view.reload).toHaveBeenCalledTimes(1));
  expect(api.deleteTask).toHaveBeenCalledTimes(1);
  expect(api.deleteTask).toHaveBeenCalledWith({ taskID: 48 });
});
