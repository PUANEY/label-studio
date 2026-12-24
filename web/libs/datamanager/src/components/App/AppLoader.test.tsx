import { act, render, screen } from "@testing-library/react";
import { AppLoader } from "./App";

const wait = (milliseconds: number) => new Promise((resolve) => window.setTimeout(resolve, milliseconds));

describe("full-screen project loader", () => {
  it("delays brief loads and exposes the branded mark as an accessible status", async () => {
    const view = render(<AppLoader active />);
    expect(screen.queryByRole("status")).toBeNull();

    await act(() => wait(140));
    expect(screen.getByRole("status").textContent).toContain("Loading project");
    expect(screen.getByRole("status").querySelectorAll("[aria-hidden='true'] > span")).toHaveLength(4);

    view.rerender(<AppLoader active={false} />);
    expect(screen.getByRole("status")).toBeInTheDocument();
    await act(() => wait(220));
    expect(screen.getByRole("status")).toBeInTheDocument();
    await act(() => wait(160));
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("switches to a settled message instead of animating indefinitely", async () => {
    render(<AppLoader active />);
    await act(() => wait(8_150));
    expect(screen.getByRole("status").textContent).toContain("Still loading");
    expect(screen.getByRole("status").className).toContain("settled");
  }, 10_000);
});
