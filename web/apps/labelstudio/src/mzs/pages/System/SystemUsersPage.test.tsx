import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MzsAntProvider } from "../../ui/theme";

globalThis.location ??= window.location;
globalThis.ShadowRoot ??= window.ShadowRoot;

const auth = await import("@humansignal/core/providers/AuthProvider");
const api = await import("../../api");
const { mzsKeys } = await import("../../api/hooks");
const { getLocale, setLocale } = await import("../../i18n");
const { SystemUsersPage } = await import("./SystemUsersPage");

const previousLocale = getLocale();
let client: QueryClient;
beforeEach(() => {
  spyOn(auth, "useAuth").mockReturnValue({ user: { id: 3 }, isLoading: false } as never);
  window.localStorage.setItem("mzs.api.mode", "mock");
  api.resetMock();
  setLocale("en-US");
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
});
afterEach(() => {
  client.clear();
  api.resetMock();
  window.localStorage.removeItem("mzs.api.mode");
  setLocale(previousLocale);
});

async function renderUsers(permissions?: string[]) {
  if (permissions) {
    const { data } = await api.mzsRequest<object>("GET", "/me/access");
    client.setQueryData(mzsKeys.access, { ...data, permissions });
  }
  render(
    <QueryClientProvider client={client}>
      <MzsAntProvider>
        <SystemUsersPage />
      </MzsAntProvider>
    </QueryClientProvider>,
  );
  await screen.findByTestId("mzs-users-table");
}

async function saveAndGetVariables() {
  fireEvent.click(screen.getByTestId("mzs-user-save"));
  await waitFor(() => expect(client.getMutationCache().getAll()[0]?.state.status).toBe("success"));
  return client.getMutationCache().getAll()[0].state.variables;
}

it("uses native M0 table controls and omits roles for a user manager", async () => {
  await renderUsers(["system.users.manage"]);
  fireEvent.click(screen.getByTestId("mzs-user-edit-11"));
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(await saveAndGetVariables()).toEqual({
    memberId: 11,
    version: 1,
    patch: { display_name: "王质检", enabled: true },
  });
  expect(screen.getByTestId("mzs-users-table").querySelector(".mzs-ant-table")).toBeTruthy();
});

it("invites a member without role_ids when the user can only manage members", async () => {
  await renderUsers(["system.users.manage"]);
  expect(client.getQueryData(mzsKeys.roles({ page_size: 100 }))).toBeUndefined();
  fireEvent.click(screen.getByTestId("mzs-user-create"));
  fireEvent.change(screen.getByTestId("mzs-user-email"), { target: { value: "new-member@mzs.local" } });
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(await saveAndGetVariables()).toEqual({
    email: "new-member@mzs.local",
    display_name: undefined,
    enabled: true,
  });
});

it("omits role_ids for an ordinary edit even when the user can assign roles", async () => {
  await renderUsers();
  fireEvent.click(screen.getByTestId("mzs-user-edit-13"));
  expect(await saveAndGetVariables()).toEqual({
    memberId: 13,
    version: 1,
    patch: { display_name: "王十九", enabled: true },
  });
});

it("submits changed roles when both management capabilities are present", async () => {
  await renderUsers();
  fireEvent.click(screen.getByTestId("mzs-user-edit-11"));
  fireEvent.click(await screen.findByTestId("mzs-user-role-annotator"));
  const variables = (await saveAndGetVariables()) as { patch: { role_ids: number[] } };
  expect(variables.patch.role_ids).toHaveLength(1);
});

it("keeps the edit open and shows the localized version conflict", async () => {
  await renderUsers();
  fireEvent.click(screen.getByTestId("mzs-user-edit-11"));
  fireEvent.change(screen.getByTestId("mzs-user-name"), { target: { value: "Local edit" } });
  const external = await api.mzsRequest("PATCH", "/system/users/11", {
    ifMatch: 1,
    body: { display_name: "External edit" },
  });
  expect(external.version).toBe('"2"');
  fireEvent.click(screen.getByTestId("mzs-user-save"));
  await waitFor(() =>
    expect(client.getMutationCache().getAll()[0]?.state.variables).toEqual({
      memberId: 11,
      version: 1,
      patch: { display_name: "Local edit", enabled: true },
    }),
  );
  expect((await screen.findByTestId("mzs-user-form-error")).textContent).toContain("Someone else changed this data");
  expect(screen.getByDisplayValue("Local edit")).toBeTruthy();
});
