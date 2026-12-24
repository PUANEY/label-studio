import { act, render, screen } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { AppLoader } from "./App";

const wait = (milliseconds: number) => new Promise((resolve) => window.setTimeout(resolve, milliseconds));

describe("full-screen project loader", () => {
  it("delays brief loads and exposes the branded mark as an accessible status", async () => {
    const view = render(<AppLoader active />);
    expect(screen.queryByRole("status")).toBeNull();

    await act(() => wait(140));
    expect(screen.getByRole("status").textContent).toContain("Loading project");
    const orbit = screen.getByRole("status").querySelector("[aria-hidden='true']");
    expect(orbit?.className).toContain("app-loader__orbit");
    expect(orbit?.querySelectorAll("span")).toHaveLength(2);
    expect(orbit?.className).not.toContain("app-loader__mark");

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

  it("uses the brand token for its arcs and disables motion for reduced-motion users", () => {
    const styles = readFileSync(new URL("./App.prefix.css", import.meta.url), "utf8");
    expect(styles).toContain("border-top-color: var(--mzs-brand)");
    expect(styles).toContain("prefers-reduced-motion: reduce");
    expect(styles).toMatch(/prefers-reduced-motion: reduce[\s\S]*?app-loader__orbit[\s\S]*?animation: none/);
    expect(styles).not.toContain("persimmon_400");
    expect(styles).not.toContain("app-loader__mark");
  });
});
