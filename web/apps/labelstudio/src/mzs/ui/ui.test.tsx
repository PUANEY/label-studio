import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { PageLayout } from "../components/PageLayout";
import { Button, Form, Input, Select } from "./antd";
import { MzsAntProvider } from "./theme";
import { DangerConfirm, DataTable, EmptyState, FilterBar, FormModal, PageDrawer, PageHeader, StatusTag } from "./index";

beforeEach(() => {
  globalThis.ShadowRoot ??= window.ShadowRoot;
  globalThis.HTMLBodyElement ??= window.HTMLBodyElement;
  globalThis.HTMLHtmlElement ??= window.HTMLHtmlElement;
});

it("mounts controlled dialogs in the shell overlay root and their Select inside the dialog", async () => {
  render(
    <MzsAntProvider locale="en-US">
      <FormModal open title="Edit model" onCancel={() => {}} onSubmit={() => {}}>
        <Select aria-label="Provider" options={[{ value: "local", label: "Local" }]} />
      </FormModal>
    </MzsAntProvider>,
  );
  const dialog = await screen.findByRole("dialog");
  const overlay = document.querySelector("[data-mzs-overlay-root]");
  expect(overlay?.contains(dialog)).toBe(true);
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "Provider" }));
  await waitFor(() => expect(dialog.querySelector(".mzs-ant-select-dropdown")).toBeInTheDocument());
});

it("renders a page heading, filter controls, an empty action and a readable status", () => {
  render(
    <>
      <PageHeader title="Models" description="Manage model connections" actions={<Button>Add</Button>} />
      <FilterBar label="Model filters" actions={<Button>Clear</Button>}>
        <Input aria-label="Search models" />
      </FilterBar>
      <EmptyState description="No matches" action={<Button>Reset search</Button>} />
      <StatusTag tone="success">Ready</StatusTag>
    </>,
  );

  expect(screen.getByRole("heading", { level: 1, name: "Models" })).toBeInTheDocument();
  expect(screen.getByText("Manage model connections")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Add" })).toBeInTheDocument();
  const filters = screen.getByRole("group", { name: "Model filters" });
  expect(within(filters).getByRole("textbox", { name: "Search models" })).toBeInTheDocument();
  expect(within(filters).getByRole("button", { name: "Clear" })).toBeInTheDocument();
  expect(screen.getByText("No matches")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Reset search" })).toBeInTheDocument();
  expect(screen.getByText("Ready")).toBeInTheDocument();
});

it("keeps list filters and top actions in the same header before the list content", () => {
  const onRefresh = mock(() => {});
  render(
    <PageLayout
      title="Deliveries"
      description="Track exports"
      filters={
        <FilterBar label="Delivery filters">
          <Input aria-label="Search deliveries" />
        </FilterBar>
      }
      actions={<Button onClick={onRefresh}>Refresh</Button>}
    >
      <div>Delivery results</div>
    </PageLayout>,
  );

  const header = screen.getByTestId("mzs-list-header");
  expect(within(header).getByRole("heading", { level: 1, name: "Deliveries" })).toBeInTheDocument();
  expect(within(header).getByRole("group", { name: "Delivery filters" })).toBeInTheDocument();
  fireEvent.click(within(header).getByRole("button", { name: "Refresh" }));
  expect(onRefresh).toHaveBeenCalledTimes(1);
  expect(header).not.toContainElement(screen.getByText("Delivery results"));
});

it("forwards controlled pagination and supports explicitly disabling it", () => {
  const onChange = mock(() => {});
  const columns = [{ title: "Name", dataIndex: "name" }];
  const dataSource = [{ id: 1, name: "Alpha" }];
  const { rerender } = render(
    <DataTable
      rowKey="id"
      columns={columns}
      dataSource={dataSource}
      pagination={{ current: 1, pageSize: 10, total: 30, onChange }}
    />,
  );

  fireEvent.click(screen.getByTitle("Next Page"));
  expect(onChange).toHaveBeenCalledWith(2, 10);
  expect(screen.getByText("Alpha")).toBeInTheDocument();
  rerender(<DataTable rowKey="id" columns={columns} dataSource={dataSource} pagination={false} />);
  expect(screen.queryByTitle("Next Page")).toBeNull();
});

it("forwards table loading and custom empty content", () => {
  const { container, rerender } = render(<DataTable loading locale={{ emptyText: "Nothing here" }} />);
  expect(container.querySelector('[aria-busy="true"]')).toBeInTheDocument();
  rerender(<DataTable loading={false} locale={{ emptyText: "Nothing here" }} />);
  expect(container.querySelector('[aria-busy="true"]')).toBeNull();
  expect(screen.getByText("Nothing here")).toBeInTheDocument();
});

it("validates a typed form and blocks submissions when disabled or pending", async () => {
  const onSubmit = mock((_values: { name: string }) => {});
  const modal = (disabled = false, loading = false) => (
    <FormModal<{ name: string }>
      open
      title="Edit model"
      okText="Save"
      onCancel={() => {}}
      onSubmit={onSubmit}
      disabled={disabled}
      loading={loading}
    >
      <Form.Item name="name" label="Name" rules={[{ required: true, message: "Enter a name" }]}>
        <Input />
      </Form.Item>
    </FormModal>
  );
  const { rerender } = render(modal());
  const save = () => screen.getByRole("button", { name: /Save/ });
  fireEvent.click(save());
  expect(await screen.findByText("Enter a name")).toBeInTheDocument();
  expect(onSubmit).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("textbox", { name: "Name" }), { target: { value: "Alpha" } });
  rerender(modal(true));
  expect(save()).toBeDisabled();
  fireEvent.submit(screen.getByRole("form", { name: "Edit model" }));
  rerender(modal(false, true));
  expect(save()).toBeDisabled();
  expect(within(save()).getByRole("img", { name: "loading" })).toBeInTheDocument();
  expect(onSubmit).not.toHaveBeenCalled();
  rerender(modal());
  fireEvent.click(save());
  await waitFor(() => expect(onSubmit).toHaveBeenCalledExactlyOnceWith({ name: "Alpha" }));
});

it("requires explicit confirmation and blocks destructive actions while pending or disabled", () => {
  const onConfirm = mock(() => {});
  const onCancel = mock(() => {});
  const confirm = (loading = false, disabled = false) => (
    <DangerConfirm
      open
      title="Delete model?"
      confirmText="Delete"
      cancelText="Keep model"
      onConfirm={onConfirm}
      onCancel={onCancel}
      loading={loading}
      disabled={disabled}
    />
  );
  const { rerender } = render(confirm());
  expect(document.activeElement).not.toBe(screen.getByRole("button", { name: "Delete" }));
  fireEvent.click(screen.getByRole("button", { name: "Keep model" }));
  expect(onCancel).toHaveBeenCalledTimes(1);
  expect(onConfirm).not.toHaveBeenCalled();
  rerender(confirm(false, true));
  expect(screen.getByRole("button", { name: "Delete" })).toBeDisabled();
  rerender(confirm(true));
  const button = screen.getByRole("button", { name: /Delete/ });
  expect(button).toBeDisabled();
  expect(within(button).getByRole("img", { name: "loading" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Keep model" })).toBeDisabled();
  rerender(confirm());
  fireEvent.click(screen.getByRole("button", { name: "Delete" }));
  expect(onConfirm).toHaveBeenCalledTimes(1);
});

it("forwards controlled drawer visibility, close and loading", async () => {
  const onClose = mock(() => {});
  const drawer = (open: boolean, loading = false) => (
    <PageDrawer open={open} onClose={onClose} loading={loading} title="Model details">
      Endpoint configuration
    </PageDrawer>
  );
  const { rerender } = render(drawer(false));
  expect(screen.queryByRole("dialog")).toBeNull();
  rerender(drawer(true, true));
  expect(screen.queryByText("Endpoint configuration")).toBeNull();
  rerender(drawer(true));
  const dialog = await screen.findByRole("dialog", { name: "Model details" });
  expect(within(dialog).getByText("Endpoint configuration")).toBeInTheDocument();
  fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));
  expect(onClose).toHaveBeenCalledTimes(1);
});
