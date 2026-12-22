import { afterEach, expect, it } from "bun:test";
import { act, cleanup, render, screen } from "@testing-library/react";
import { setLocale } from "@humansignal/core/lib/i18n";
import { MemoryRouter } from "react-router-dom";

globalThis.location ??= window.location;
const { MenuLayout } = await import("./index");

afterEach(() => {
  cleanup();
  setLocale("en-US");
});

it("localizes native settings navigation and keeps the same project links in English", () => {
  const url = "/projects/42/settings";
  const links = [
    ["storage", "云存储", "Cloud Storage"],
    ["labeling", "标注界面", "Labeling Interface"],
    ["annotation", "标注", "Annotation"],
    ["ml", "模型", "Model"],
    ["predictions", "预测", "Predictions"],
    ["webhooks", "Webhook", "Webhooks"],
    ["danger-zone", "危险操作", "Danger Zone"],
  ];
  setLocale("zh-CN");
  render(
    <MemoryRouter>
      <MenuLayout match={{ url }}>Settings content</MenuLayout>
    </MemoryRouter>,
  );

  for (const [path, zh] of links) {
    expect(screen.getByRole("link", { name: zh })).toHaveAttribute("href", `${url}/${path}`);
  }
  act(() => setLocale("en-US"));
  for (const [path, , en] of links) {
    expect(screen.getByRole("link", { name: en })).toHaveAttribute("href", `${url}/${path}`);
  }
});
