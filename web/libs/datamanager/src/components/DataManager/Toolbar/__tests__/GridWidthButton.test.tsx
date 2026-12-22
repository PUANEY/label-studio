import { describe, expect, it, mock } from "bun:test";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Provider } from "mobx-react";
import { GridWidthButton } from "../GridWidthButton";
import { RefreshButton } from "../RefreshButton";

const renderWithView = (overrides = {}) => {
  const view = {
    type: "grid",
    gridWidth: 4,
    gridFitImagesToWidth: false,
    fieldsAsColumns: [{ type: "Image" }],
    isLockedByManager: false,
    setGridWidth: mock(),
    setFitImagesToWidth: mock(),
    ...overrides,
  };
  render(
    <Provider store={{ currentView: view }}>
      <GridWidthButton size="medium" />
    </Provider>,
  );
  return view;
};

const open = () => act(() => fireEvent.click(screen.getByTestId("dm-grid-width-button")));

describe("GridWidthButton", () => {
  it("lets the Button size and center the grid and refresh icons", () => {
    render(
      <Provider store={{ currentView: { type: "grid" } }}>
        <GridWidthButton size="small" />
        <RefreshButton size="small" />
      </Provider>,
    );

    for (const name of ["Grid settings", "Refresh data"]) {
      const icon = screen.getByRole("button", { name }).querySelector(":scope > span > svg");
      expect(icon).toHaveAttribute("width", "1em");
      expect(icon).toHaveAttribute("height", "1em");
    }
  });
  it("hands a new column count to the view", async () => {
    const view = renderWithView();
    await open();

    fireEvent.change(screen.getByLabelText("Columns"), { target: { value: "6" } });
    await waitFor(() => expect(view.setGridWidth).toHaveBeenCalledWith(6));
    expect(view.setFitImagesToWidth).not.toHaveBeenCalled();
  });

  it("hands the fit images toggle to the view", async () => {
    const view = renderWithView();
    await open();

    fireEvent.click(screen.getByLabelText("Fit images to width"));
    await waitFor(() => expect(view.setFitImagesToWidth).toHaveBeenCalledWith(true));
  });

  it("shows nothing outside the grid view", () => {
    renderWithView({ type: "list" });
    expect(screen.queryByTestId("dm-grid-width-button")).toBeNull();
  });
});
