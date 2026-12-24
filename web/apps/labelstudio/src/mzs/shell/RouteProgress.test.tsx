import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter } from "react-router-dom";
import type { ReactNode } from "react";
import { t } from "../i18n";
import { RouteProgress } from "./RouteProgress";

const renderProgress = (children: ReactNode = null) => {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return {
    queryClient,
    ...render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={["/"]}>
          <RouteProgress />
          {children}
        </MemoryRouter>
      </QueryClientProvider>,
    ),
  };
};

describe("RouteProgress", () => {
  it("stays quiet on first render, announces a route transition, then clears", async () => {
    const user = userEvent.setup();
    renderProgress(<Link to="/projects">Projects</Link>);
    const progress = screen.getByTestId("mzs-route-progress");

    expect(progress.getAttribute("aria-hidden")).toBe("true");
    expect(progress.getAttribute("aria-live")).toBe("polite");

    await user.click(screen.getByRole("link", { name: "Projects" }));
    await waitFor(() => expect(progress.getAttribute("data-state")).toBe("visible"));
    expect(progress.textContent).toContain(t("shell.routeProgress"));
    await waitFor(() => expect(progress.getAttribute("data-state")).toBe("hidden"));
  });

  it("delays query feedback and hides it after the request settles", async () => {
    const { queryClient } = renderProgress();
    let resolveRequest!: (value: string) => void;
    const request = queryClient.fetchQuery({
      queryKey: ["mzs", "route-progress-test"],
      queryFn: () => new Promise<string>((resolve) => (resolveRequest = resolve)),
    });
    const progress = screen.getByTestId("mzs-route-progress");

    expect(progress.getAttribute("aria-hidden")).toBe("true");
    await waitFor(() => expect(progress.getAttribute("data-state")).toBe("visible"));
    resolveRequest("done");
    await request;
    await waitFor(() => expect(progress.getAttribute("data-state")).toBe("hidden"));
  });
});
