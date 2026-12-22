import { afterEach, expect, it, mock, spyOn } from "bun:test";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";

// The API provider reads location at import time.
globalThis.location ??= window.location;

const ApiProvider = await import("../../../providers/ApiProvider");
const ProjectProvider = await import("../../../providers/ProjectProvider");
const { Inner } = await import("./ImportModal");

const importPath = "/projects/45/data/import?tab=1";
const dataPath = "/projects/45/data?tab=1";

function CurrentPath() {
  const { pathname, search } = useLocation();
  return <output>{pathname + search}</output>;
}

function renderImport() {
  const callApi = mock(async (method: string, options?: { params: { ids?: string } }) => {
    if (method === "fileUploads") {
      const ids: number[] = JSON.parse(options?.params.ids ?? "[]");
      return ids.map((id) => ({ id, file: id === 7 ? "staged-first.jpg" : "staged-second.jpg" }));
    }
    return { deleted: 2 };
  });
  spyOn(ApiProvider, "useAPI").mockReturnValue({ callApi } as never);
  spyOn(ProjectProvider, "useProject").mockReturnValue({ project: { id: 45 } } as never);
  render(
    <MemoryRouter initialEntries={[importPath]}>
      <Inner />
      <CurrentPath />
    </MemoryRouter>,
  );
  return callApi;
}

afterEach(() => {
  cleanup();
  mock.restore();
});

it("returns to Data Manager without deleting when no uploads are pending", async () => {
  const callApi = renderImport();
  fireEvent.click(screen.getByRole("button", { name: "Cancel import" }));

  await screen.findByText(dataPath);
  expect(callApi.mock.calls.filter(([method]) => method === "deleteFileUploads")).toEqual([]);
});

it.each(["Cancel button", "Escape"])("deletes pending uploads before leaving via %s", async (action) => {
  const callApi = renderImport();
  spyOn(ApiProvider.API, "invoke").mockResolvedValue({ file_upload_ids: [7, 9], data_columns: [] } as never);
  const input = document.querySelector('input[type="file"]')!;
  fireEvent.change(input, {
    target: { files: [new File(["1"], "first.jpg"), new File(["2"], "second.jpg")] },
  });
  await screen.findByText("staged-second.jpg");

  const cancel = screen.getByRole<HTMLButtonElement>("button", { name: "Cancel import" });
  await waitFor(() => expect(cancel.disabled).toBe(false));
  if (action === "Escape") {
    fireEvent.keyDown(document, { key: "Escape" });
  } else {
    fireEvent.click(cancel);
  }

  expect(callApi).toHaveBeenCalledWith("deleteFileUploads", {
    params: { pk: 45 },
    body: { file_upload_ids: [7, 9] },
  });
  await screen.findByText(dataPath);
});

it("waits for every pending batch before deleting staged uploads", async () => {
  const callApi = renderImport();
  const first = Promise.withResolvers<unknown>();
  const second = Promise.withResolvers<unknown>();
  spyOn(ApiProvider.API, "invoke")
    .mockImplementationOnce(() => first.promise as never)
    .mockImplementationOnce(() => second.promise as never);
  const input = document.querySelector('input[type="file"]')!;
  for (const name of ["first.jpg", "second.jpg"]) {
    fireEvent.change(input, { target: { files: [new File([name], name)] } });
  }
  await act(async () => first.resolve({ file_upload_ids: [7], data_columns: [] }));
  await screen.findByText("staged-first.jpg");
  const cancel = screen.getByRole<HTMLButtonElement>("button", { name: "Cancel import" });
  expect(cancel.disabled).toBe(true);
  fireEvent.keyDown(document, { key: "Escape" });
  expect(screen.getByText(importPath)).toBeInTheDocument();
  expect(callApi.mock.calls.some(([method]) => method === "deleteFileUploads")).toBe(false);

  await act(async () => second.resolve({ file_upload_ids: [9], data_columns: [] }));
  await waitFor(() => expect(cancel.disabled).toBe(false));
  fireEvent.click(cancel);
  await screen.findByText(dataPath);
  expect(callApi).toHaveBeenCalledWith("deleteFileUploads", {
    params: { pk: 45 },
    body: { file_upload_ids: [7, 9] },
  });
});
