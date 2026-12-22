import { afterEach, expect, it, spyOn } from "bun:test";
import { setLocale } from "@humansignal/core/lib/i18n";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

globalThis.location ??= window.location;

const ApiProvider = await import("../../../providers/ApiProvider");
const { ImportPage } = await import("./Import");

afterEach(() => {
  cleanup();
  setLocale("en-US");
});

it("sends same-name files in distinct multipart fields and retains both file objects", async () => {
  const api = spyOn(ApiProvider, "useAPI").mockReturnValue({ callApi: async () => [] } as never);
  const invoke = spyOn(ApiProvider.API, "invoke").mockResolvedValue({ file_upload_ids: [], data_columns: [] } as never);
  try {
    const files = [new File(["first"], "同名.jpg"), new File(["second image"], "同名.jpg")];
    const { container } = render(<ImportPage project={{ id: 45 }} addColumns={() => undefined} />);
    fireEvent.change(container.querySelector('input[type="file"]')!, { target: { files } });

    await waitFor(() => expect(invoke).toHaveBeenCalledTimes(1));
    const [, params, request] = invoke.mock.calls[0];
    expect(params).toEqual({ pk: 45 });
    const parts = Array.from((request?.body as FormData).entries());
    expect(new Set(parts.map(([field]) => field)).size).toBe(2);
    expect(parts.map(([, file]) => file)).toEqual(files);
    expect(parts.map(([, file]) => [(file as File).name, (file as File).size])).toEqual([
      ["同名.jpg", 5],
      ["同名.jpg", 12],
    ]);
  } finally {
    invoke.mockRestore();
    api.mockRestore();
  }
});

it("updates the native import controls and file hints when the locale changes", () => {
  const api = spyOn(ApiProvider, "useAPI").mockReturnValue({} as never);
  try {
    render(<ImportPage project={{}} />);
    expect(screen.getByRole("textbox", { name: "Dataset URL" })).toBeInTheDocument();

    act(() => setLocale("zh-CN"));
    expect(screen.getByRole("textbox", { name: "数据集 URL" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "添加 URL" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "上传文件" })).toBeInTheDocument();
    expect(screen.getByText(/将文件拖放到此处/)).toBeInTheDocument();
    expect(screen.getByText("结构化数据")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /云存储文档/ })).toHaveAttribute(
      "href",
      "https://labelstud.io/guide/storage.html",
    );
  } finally {
    api.mockRestore();
  }
});
