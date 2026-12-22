import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import type { SystemRole } from "../../types";

globalThis.location ??= window.location;

const auth = await import("@humansignal/core/providers/AuthProvider");
const { mzsRequest, resetMock } = await import("../../api");
const request = async <T,>(...args: Parameters<typeof mzsRequest<T>>) => (await mzsRequest<T>(...args)).data;
const { getLocale, setLocale } = await import("../../i18n");
const { SystemRolesPage } = await import("./SystemRolesPage");
const initialLocale = getLocale();

beforeEach(() => {
  spyOn(auth, "useAuth").mockReturnValue({ user: { id: 3 }, isLoading: false } as never);
  window.localStorage.setItem("mzs.api.mode", "mock");
  resetMock();
  setLocale("en-US");
});

afterEach(() => {
  window.localStorage.removeItem("mzs.api.mode");
  setLocale(initialLocale);
});

const renderRoles = () =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <SystemRolesPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );

it("protects built-in roles and allows manager and annotator permission changes", async () => {
  renderRoles();
  await screen.findByTestId("mzs-roles-table");
  for (const key of ["admin", "manager", "annotator"]) {
    expect(screen.getByTestId(`mzs-role-toggle-${key}`).hasAttribute("disabled")).toBe(true);
    expect(screen.getByTestId(`mzs-role-delete-${key}`).hasAttribute("disabled")).toBe(true);
  }
  expect(screen.getByTestId("mzs-role-assign-admin").hasAttribute("disabled")).toBe(true);
  for (const key of ["manager", "annotator"]) {
    fireEvent.click(screen.getByTestId(`mzs-role-assign-${key}`));
    const permission = await screen.findByTestId("mzs-perm-system.roles.manage");
    fireEvent.click(permission);
    fireEvent.click(screen.getByTestId("mzs-perm-save"));
    const id = key === "manager" ? 2 : 3;
    await waitFor(async () => {
      const role = await request<SystemRole>("GET", `/system/roles/${id}`);
      expect(role.permission_codes).toContain("system.roles.manage");
      expect(role.version).toBe(2);
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  }
});

it("shows a permission-save version conflict and keeps the drawer open", async () => {
  renderRoles();
  fireEvent.click(await screen.findByTestId("mzs-role-assign-manager"));
  const manager = await request<SystemRole>("GET", "/system/roles/2");
  await request("PATCH", "/system/roles/2", { ifMatch: manager.version, body: { description: "Concurrent edit" } });
  fireEvent.click(await screen.findByTestId("mzs-perm-save"));
  expect(await screen.findByText("Someone else changed this data. Refresh and retry.")).toBeTruthy();
  expect(screen.getByRole("dialog")).toBeTruthy();
});

it("keeps the edit dialog open and displays a stale role version error", async () => {
  renderRoles();
  fireEvent.click(await screen.findByTestId("mzs-role-edit-manager"));
  const manager = await request<SystemRole>("GET", "/system/roles/2");
  await request("PATCH", "/system/roles/2", { ifMatch: manager.version, body: { description: "Concurrent edit" } });
  fireEvent.change(screen.getByTestId("mzs-role-name"), { target: { value: "Stale name" } });
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Save", exact: true }));
  expect((await screen.findByTestId("mzs-role-form-error")).textContent).toContain(
    "Someone else changed this data. Refresh and retry.",
  );
  expect(screen.getByRole("dialog")).toBeTruthy();
});

it("toggles and deletes a custom role using its current version", async () => {
  const role = await request<SystemRole>("POST", "/system/roles", {
    idempotencyKey: crypto.randomUUID(),
    body: { key: "custom", name: "Custom", enabled: true },
  });
  renderRoles();
  const toggle = await screen.findByTestId("mzs-role-toggle-custom");
  fireEvent.click(toggle);
  await waitFor(() => expect(toggle.getAttribute("aria-checked")).toBe("false"));
  expect((await request<SystemRole>("GET", `/system/roles/${role.id}`)).version).toBe(role.version + 1);
  fireEvent.click(screen.getByTestId("mzs-role-delete-custom"));
  fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Delete", exact: true }));
  await waitFor(() => expect(screen.queryByTestId("mzs-role-toggle-custom")).toBeNull());
});
