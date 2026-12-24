import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { mzsRequest, resetMock, setMockScenario } from "../../api";
import { getLocale, setLocale } from "../../i18n";
import type { MenuNode, Paginated } from "../../types";
import { MzsAntProvider } from "../../ui/theme";
import { SystemMenusPage } from "./SystemMenusPage";

const initialLocale = getLocale();

const renderMenus = () =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MzsAntProvider locale="en-US">
        <SystemMenusPage />
      </MzsAntProvider>
    </QueryClientProvider>,
  );

describe("SystemMenusPage", () => {
  beforeEach(() => {
    window.localStorage.setItem("mzs.api.mode", "mock");
    resetMock();
    setLocale("en-US");
  });

  afterEach(() => {
    window.localStorage.removeItem("mzs.api.mode");
    setLocale(initialLocale);
  });

  it("uses accessible M0 filters and shows route selection only for pages", async () => {
    renderMenus();
    expect(await screen.findByRole("group", { name: "Menu management" })).toBeTruthy();
    await screen.findByTestId("mzs-menus-table");
    fireEvent.click(screen.getByTestId("mzs-menu-create"));

    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByTestId("mzs-menu-route")).toBeTruthy();
    // AntD's popup positioning reads these constructors from the browser global.
    globalThis.HTMLBodyElement ??= window.HTMLBodyElement;
    globalThis.HTMLHtmlElement ??= window.HTMLHtmlElement;
    fireEvent.mouseDown(dialog.getByRole("combobox", { name: "Type" }));
    fireEvent.click(await screen.findByText("Directory", { selector: ".mzs-ant-select-item-option-content" }));
    expect(dialog.queryByTestId("mzs-menu-route")).toBeNull();
  });

  it("requires a whitelisted page route before saving a page menu", async () => {
    renderMenus();
    await screen.findByTestId("mzs-menus-table");
    fireEvent.click(screen.getByTestId("mzs-menu-create"));
    const dialog = within(await screen.findByRole("dialog"));
    fireEvent.change(dialog.getByTestId("mzs-menu-key"), { target: { value: "missing_route" } });
    fireEvent.change(dialog.getByTestId("mzs-menu-title-zh"), { target: { value: "缺少路由" } });
    fireEvent.change(dialog.getByTestId("mzs-menu-title-en"), { target: { value: "Missing route" } });
    fireEvent.click(dialog.getByRole("button", { name: "Save" }));
    expect((await screen.findByTestId("mzs-menu-form-error")).textContent).toContain(
      "A page menu must select an in-app route",
    );
    expect(dialog.getByTestId("mzs-menu-key")).toBeTruthy();
  });

  it("protects built-in menus and shows a stale edit conflict inside the dialog", async () => {
    const {
      data: { results },
    } = await mzsRequest<Paginated<MenuNode>>("GET", "/system/menus");
    const node = results.find((menu) => menu.system)!;
    renderMenus();
    expect((await screen.findByTestId<HTMLButtonElement>(`mzs-menu-delete-${node.key}`)).disabled).toBe(true);
    fireEvent.click(screen.getByTestId(`mzs-menu-edit-${node.key}`));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByRole<HTMLButtonElement>("switch", { name: "Enabled" }).disabled).toBe(true);

    await mzsRequest("PATCH", `/system/menus/${node.id}`, { body: { order: node.order + 1 }, ifMatch: node.version });
    fireEvent.click(dialog.getByRole("button", { name: "Save" }));
    expect(await dialog.findByText("Someone else changed this data. Refresh and retry.")).toBeTruthy();
  });

  it("keeps delete confirmation open when a filtered menu still has children", async () => {
    const { data: parent } = await mzsRequest<MenuNode>("POST", "/system/menus", {
      body: { type: "directory", key: "menu-test-parent", title_zh: "测试目录", title_en: "Test directory" },
    });
    await mzsRequest<MenuNode>("POST", "/system/menus", {
      body: {
        type: "button",
        key: "menu-test-action",
        title_zh: "测试按钮",
        title_en: "Test action",
        parent_id: parent.id,
      },
    });
    renderMenus();
    expect((await screen.findByTestId<HTMLButtonElement>(`mzs-menu-delete-${parent.key}`)).disabled).toBe(true);

    fireEvent.change(screen.getByTestId("mzs-menu-search"), { target: { value: parent.key } });
    await waitFor(() =>
      expect(screen.getByTestId<HTMLButtonElement>(`mzs-menu-delete-${parent.key}`).disabled).toBe(false),
    );
    fireEvent.click(screen.getByTestId(`mzs-menu-delete-${parent.key}`));
    const dialog = within(await screen.findByRole("dialog"));
    fireEvent.click(dialog.getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("This menu still has children; move or remove them first")).toBeTruthy();
    expect(dialog.getByRole("button", { name: "Cancel" })).toBeTruthy();
  });

  it("blocks access without the menu management permission", async () => {
    setMockScenario("annotator");
    renderMenus();
    expect(await screen.findByTestId("mzs-no-permission")).toBeTruthy();
    expect(screen.queryByTestId("mzs-menu-create")).toBeNull();
  });
});
