import { afterAll, afterEach, describe, expect, it, mock, spyOn } from "bun:test";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { ff } from "@humansignal/core";
import { setLocale } from "@humansignal/core/lib/i18n";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Router } from "react-router-dom";
import { createMemoryHistory } from "history";
import { ApiContext } from "../../../../providers/ApiProvider";
import { cn } from "../../../../utils/bem";

// AsyncPage reads the bare `location` while its module loads, which this app's test setup does not define.
globalThis.location ??= window.location;

// mock.module is process-wide in Bun, so put the real modules back once this file is done.
const realStorageProviderForm = { ...(await import("@humansignal/app-common/blocks/StorageProviderForm")) };

afterAll(() => {
  mock.module("@humansignal/app-common/blocks/StorageProviderForm", () => realStorageProviderForm);
});

mock.module("@humansignal/app-common/blocks/StorageProviderForm", () => ({
  StorageProviderForm: ({ dataTestId, title, providers }) => (
    <div data-testid={dataTestId}>
      {title}
      <div data-testid="s3-bucket-label">{providers.s3.fields.find(({ name }) => name === "bucket").label}</div>
      <div data-testid="local-files-title">{providers.localfiles.title}</div>
      {providers.s3s.badge}
      {providers.s3s.fields[0].content}
    </div>
  ),
}));

const { StorageSet } = await import("../StorageSet");
const { StorageSettings } = await import("../StorageSettings");

const renderStorageSet = () =>
  render(
    <StorageSet
      title="Source Cloud Storage"
      target="import"
      rootClass={cn("storage-settings")}
      buttonLabel="Add Source Storage"
      storageTypes={[{ name: "s3", title: "AWS S3" }]}
      storages={[]}
      storagesLoaded
      loading={false}
      loaded
      fetchStorages={() => {}}
    />,
  );

const openAddSourceStorage = () => fireEvent.click(screen.getByTestId("add-source-storage-button"));

describe("StorageSet storage dialog", () => {
  afterEach(() => {
    cleanup();
    mock.restore();
    setLocale("en-US");
  });

  it("localizes the imperative source dialog and updates when the locale changes", () => {
    setLocale("zh-CN");
    renderStorageSet();
    openAddSourceStorage();

    expect(screen.getByTestId("storage-form-modal")).toHaveTextContent("连接源存储");
    expect(screen.getByTestId("s3-bucket-label")).toHaveTextContent("存储桶名称");
    expect(screen.getByTestId("local-files-title")).toHaveTextContent("本地文件");
    expect(screen.getByText("企业版", { exact: true })).toBeInTheDocument();
    expect(screen.getByText("企业版功能", { exact: true })).toBeInTheDocument();
    act(() => setLocale("en-US"));
    expect(screen.getByTestId("storage-form-modal")).toHaveTextContent("Connect Source Storage");
    expect(screen.getByTestId("s3-bucket-label")).toHaveTextContent("Bucket Name");
    expect(screen.getByTestId("local-files-title")).toHaveTextContent("Local Files");
    expect(screen.getByText("Enterprise Feature", { exact: true })).toBeInTheDocument();
  });

  it("opens the localized source dialog from the existing query parameter and preserves other URL params", async () => {
    setLocale("zh-CN");
    const history = createMemoryHistory({ initialEntries: ["/projects/42/settings/storage?open=source&from=dm"] });
    const client = new QueryClient();
    const api = { callApi: async () => Object.assign([], { $meta: { ok: true } }) };

    render(
      <Router history={history}>
        <QueryClientProvider client={client}>
          <ApiContext.Provider value={api}>
            <StorageSettings />
          </ApiContext.Provider>
        </QueryClientProvider>
      </Router>,
    );

    expect(await screen.findByTestId("storage-form-modal")).toHaveTextContent("连接源存储");
    expect(screen.getByText("云存储", { exact: true })).toBeInTheDocument();
    expect(history.location.pathname).toBe("/projects/42/settings/storage");
    expect(history.location.search).toBe("?from=dm");
  });

  it("opens the storage wizard as its own dialog, not inside another one", () => {
    spyOn(ff, "isActive").mockImplementation((flag) => flag === ff.FF_NEW_STORAGES);
    renderStorageSet();

    expect(screen.queryByTestId("storage-form-modal")).toBeNull();
    openAddSourceStorage();

    expect(screen.getByTestId("storage-form-modal")).toHaveTextContent("Connect Source Storage");
    expect(document.querySelector('[data-slot="modal-window-body"]')).toBeNull();
  });

  it("opens the storage wizard when the new storages flag is off", () => {
    spyOn(ff, "isActive").mockReturnValue(false);
    renderStorageSet();

    openAddSourceStorage();

    expect(screen.getByTestId("storage-form-modal")).toHaveTextContent("Connect Source Storage");
    expect(document.querySelector('[data-slot="modal-window-body"]')).toBeNull();
  });
});
