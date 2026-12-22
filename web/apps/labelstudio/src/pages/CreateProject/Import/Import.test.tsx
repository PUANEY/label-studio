import { afterEach, expect, it, spyOn } from "bun:test";
import { setLocale } from "@humansignal/core/lib/i18n";
import { act, cleanup, render, screen } from "@testing-library/react";

globalThis.location ??= window.location;

const ApiProvider = await import("../../../providers/ApiProvider");
const { ImportPage } = await import("./Import");

afterEach(() => {
  cleanup();
  setLocale("en-US");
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
