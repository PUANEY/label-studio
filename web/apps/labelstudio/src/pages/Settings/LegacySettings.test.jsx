import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { getLocale, setLocale } from "@humansignal/core/lib/i18n";

// Config imports the legacy editor, which reads `location` during initialization.
globalThis.location ??= window.location;
const { MenuLayout, SettingsPage } = await import("./index");

it("localizes legacy settings links and route titles without changing their paths", () => {
  const locale = getLocale();
  try {
    setLocale("en-US");
    const url = "/projects/1/settings";
    render(
      <MemoryRouter initialEntries={[`${url}/labeling`]}>
        <MenuLayout match={{ url }} />
      </MemoryRouter>,
    );
    expect(screen.getByRole("link", { name: "Labeling Interface" }).getAttribute("href")).toBe(`${url}/labeling`);
    expect(SettingsPage.pages.LabelingSettings.title()).toBe("Labeling Interface");

    act(() => setLocale("zh-CN"));
    for (const name of ["常规", "标注界面", "标注", "模型", "预测", "云存储", "Webhook", "危险操作"]) {
      expect(screen.getByRole("link", { name })).toBeTruthy();
    }
    expect(screen.getByRole("link", { name: "标注界面" }).getAttribute("href")).toBe(`${url}/labeling`);
    expect(SettingsPage.pages.LabelingSettings.title()).toBe("标注界面");
    expect(SettingsPage.pages.StorageSettings.title()).toBe("云存储");
  } finally {
    act(() => setLocale(locale));
  }
});
