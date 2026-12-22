import { afterEach, describe, expect, it, mock, spyOn } from "bun:test";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { setLocale } from "@humansignal/core/lib/i18n";
import { MemoryRouter } from "react-router-dom";

globalThis.location ??= window.location;

const ApiProviderModule = await import("../../providers/ApiProvider");
const RoutesProviderModule = await import("../../providers/RoutesProvider");
const { ExportPage } = await import("./ExportPage");

const formats = [
  { name: "JSON", title: "JSON", description: "It's Label Studio Common Format" },
  { name: "CSV", title: "CSV", description: "Results in a comma-separated table.", tags: ["New"] },
  { name: "COCO", title: "COCO", disabled: true },
  { name: "FUTURE_FORMAT", title: "Future format", description: "API-provided description", tags: ["Custom"] },
];

describe("ExportPage", () => {
  afterEach(() => {
    cleanup();
    setLocale("en-US");
    mock.restore();
  });

  const renderPage = (exportRaw: () => Promise<unknown>, taskCount = 10, annotatedTaskCount = taskCount) => {
    const callApi = mock(async (method: string) => {
      if (method === "exportFormats") return formats;
      if (method === "dataManagerProject") return { task_count: taskCount, annotation_count: annotatedTaskCount };
      if (method === "exportRaw") return exportRaw();
      return null;
    });
    spyOn(ApiProviderModule, "useAPI").mockReturnValue({ callApi, handleError: mock() } as never);
    spyOn(RoutesProviderModule, "useParams").mockReturnValue({ id: 4 } as never);
    spyOn(RoutesProviderModule, "useFixedLocation").mockReturnValue({
      pathname: "/projects/4/export",
      search: "",
    } as never);
    render(
      <MemoryRouter>
        <ExportPage />
      </MemoryRouter>,
    );
    return callApi;
  };

  it.each([
    [0, 0, "项目没有任务，请先导入数据。"],
    [3, 0, "项目没有已提交的标注，暂无结果可导出。"],
  ])("disables export for %i tasks and %i annotated tasks", async (tasks, annotated, reason) => {
    setLocale("zh-CN");
    const callApi = renderPage(async () => null, tasks, annotated);

    expect(await screen.findByText(reason)).toBeInTheDocument();
    const button = screen.getByRole("button", { name: "导出数据" });
    expect(button).toBeDisabled();
    fireEvent.click(button);
    expect(callApi.mock.calls.some(([method]) => method === "exportRaw")).toBe(false);
  });

  it("exports the chosen format, as the old form sent it", async () => {
    const callApi = renderPage(async () => ({
      ok: true,
      status: 200,
      blob: async () => new Blob(),
      headers: new Headers(),
    }));
    URL.createObjectURL = mock(() => "blob:x");

    await waitFor(() => expect(screen.getByRole("radio", { name: /CSV/ })).toBeInTheDocument());
    expect(screen.getByRole("radio", { name: /COCO/ })).toBeDisabled();
    fireEvent.click(screen.getByRole("radio", { name: /CSV/ }));
    fireEvent.click(screen.getByRole("button", { name: "Export data" }));

    await waitFor(() => expect(callApi).toHaveBeenCalledWith("exportRaw", { params: { pk: 4, exportType: "CSV" } }));
  });

  it("localizes known formats and tags while submitting the stable format ID", async () => {
    setLocale("zh-CN");
    const callApi = renderPage(async () => ({ ok: false, status: 504 }));

    expect(await screen.findByText(/迈智数通用格式/)).toBeInTheDocument();
    expect(screen.queryByText(/Label Studio Common Format/)).not.toBeInTheDocument();
    expect(screen.getByText("新增")).toBeInTheDocument();
    expect(screen.getByText("API-provided description")).toBeInTheDocument();
    expect(screen.getByText("Custom")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: /CSV/ }));
    fireEvent.click(screen.getByRole("button", { name: "导出数据" }));

    await waitFor(() => expect(callApi).toHaveBeenCalledWith("exportRaw", { params: { pk: 4, exportType: "CSV" } }));
  });

  it("shows CLI and SDK options for large projects without promoting Enterprise", async () => {
    renderPage(async () => null, 1000);

    expect(await screen.findByRole("link", { name: "CLI/SDK export options" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Enterprise" })).not.toBeInTheDocument();
  });

  it("shows the timeout guidance when the export times out", async () => {
    renderPage(async () => ({ ok: false, status: 504 }));

    await waitFor(() => expect(screen.getByRole("radio", { name: /JSON/ })).toBeChecked());
    fireEvent.click(screen.getByRole("button", { name: "Export data" }));

    expect(await screen.findByText("Export timed out")).toBeInTheDocument();
    expect(screen.getByText("label-studio export 4 JSON --export-path=<output-path>")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "export snapshots via the SDK" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Label Studio Enterprise" })).not.toBeInTheDocument();
  });
});
