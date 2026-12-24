import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { resetMock } from "../../api";
import { getLocale, setLocale } from "../../i18n";
import { DeliveryCreateModal } from "./DeliveryCreateModal";

it("submits the confirmed DM task IDs and reuses the key after a lost response", async () => {
  globalThis.ShadowRoot ??= window.ShadowRoot;
  const previousFetch = globalThis.fetch;
  const previousMode = localStorage.getItem("mzs.api.mode");
  const previousLocale = getLocale();
  const projectId = 45;
  const calls: RequestInit[] = [];
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const onCreated = mock(() => undefined);
  let component: ReturnType<typeof render> | undefined;
  try {
    localStorage.setItem("mzs.api.mode", "real");
    setLocale("en-US");
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith(`/projects/${projectId}/delivery-formats`)) {
        return Response.json({ formats: [{ key: "YOLO_WITH_IMAGES", enabled: true, includes_media: true }] });
      }
      if (String(input).endsWith("/deliveries") && init?.method === "POST") {
        calls.push(init);
        if (calls.length === 1) throw new Error("connection lost");
        return Response.json({ delivery: { id: "record", number: "DL-1" }, job: { id: "job" } }, { status: 202 });
      }
      throw new Error(`Unexpected request: ${input}`);
    }) as typeof globalThis.fetch;
    component = render(
      <QueryClientProvider client={client}>
        <DeliveryCreateModal
          selection={{ projectId, projectTitle: "Fruit", taskIds: [6, 12] }}
          onClose={() => undefined}
          onCreated={onCreated}
        />
      </QueryClientProvider>,
    );
    const modal = screen.getByRole("dialog");
    expect(within(modal).queryByTestId("mzs-delivery-task-ids")).toBeNull();
    expect(within(modal).getByTestId("mzs-delivery-selection").textContent).toContain("2");
    fireEvent.change(within(modal).getByRole("textbox", { name: /Delivery name/i }), {
      target: { value: "Test export" },
    });
    const format = within(modal).getByRole("combobox", { name: /Export format/i });
    fireEvent.keyDown(format, { key: "ArrowDown", keyCode: 40 });
    const option = await screen.findByText("YOLO_WITH_IMAGES", { selector: ".ant-select-item-option-content" });
    fireEvent.click(option);
    const submit = within(modal).getByRole("button", { name: "Create" });
    fireEvent.click(submit);
    await within(modal).findByTestId("mzs-delivery-form-error");
    expect(onCreated).not.toHaveBeenCalled();
    expect(within(modal).getByDisplayValue("Test export")).toBeInTheDocument();
    fireEvent.click(submit);
    await waitFor(() => expect(onCreated).toHaveBeenCalledTimes(1));
    expect(calls).toHaveLength(2);
    expect(new Headers(calls[0].headers).get("Idempotency-Key")).toBeTruthy();
    expect(new Headers(calls[0].headers).get("Idempotency-Key")).toBe(
      new Headers(calls[1].headers).get("Idempotency-Key"),
    );
    expect(JSON.parse(String(calls[1].body))).toEqual({
      project_id: projectId,
      name: "Test export",
      format: "YOLO_WITH_IMAGES",
      scope: { type: "selected", task_ids: [6, 12] },
    });
  } finally {
    component?.unmount();
    client.clear();
    globalThis.fetch = previousFetch;
    if (previousMode === null) localStorage.removeItem("mzs.api.mode");
    else localStorage.setItem("mzs.api.mode", previousMode);
    setLocale(previousLocale);
    resetMock();
  }
});
it("disables unsupported formats with a reason and only submits an enabled format", async () => {
  globalThis.ShadowRoot ??= window.ShadowRoot;
  const previousFetch = globalThis.fetch;
  const previousMode = localStorage.getItem("mzs.api.mode");
  const previousLocale = getLocale();
  const bodies: unknown[] = [];
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const onCreated = mock(() => undefined);
  let component: ReturnType<typeof render> | undefined;
  try {
    localStorage.setItem("mzs.api.mode", "real");
    setLocale("en-US");
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith("/projects/1/delivery-formats")) {
        return Response.json({
          formats: [
            { key: "JSON", enabled: true, includes_media: false },
            { key: "YOLO", enabled: false, includes_media: false, reason: "UNSUPPORTED_FORMAT" },
          ],
        });
      }
      if (String(input).endsWith("/deliveries") && init?.method === "POST") {
        bodies.push(JSON.parse(String(init.body)));
        return Response.json({ delivery: { id: "record", number: "DL-1" }, job: { id: "job" } }, { status: 202 });
      }
      throw new Error(`Unexpected request: ${input}`);
    }) as typeof globalThis.fetch;
    component = render(
      <QueryClientProvider client={client}>
        <DeliveryCreateModal
          selection={{ projectId: 1, projectTitle: "Text dataset", taskIds: [2] }}
          onClose={() => undefined}
          onCreated={onCreated}
        />
      </QueryClientProvider>,
    );
    const modal = screen.getByRole("dialog");
    const submit = within(modal).getByRole("button", { name: "Create" });
    expect(submit).toBeDisabled();
    const format = within(modal).getByRole("combobox", { name: /Export format/i });
    fireEvent.mouseDown(format);
    const disabledOption = await screen.findByText("YOLO · This format is unavailable: UNSUPPORTED_FORMAT", {
      selector: ".ant-select-item-option-content",
    });
    const disabledRow = disabledOption.closest(".ant-select-item-option");
    expect(disabledRow?.className).toContain("disabled");
    await userEvent.click(await screen.findByText("JSON", { selector: ".ant-select-item-option-content" }));
    await userEvent.type(within(modal).getByRole("textbox", { name: /Delivery name/i }), "Text export");
    await waitFor(() => expect(submit).not.toBeDisabled());
    await userEvent.click(submit);
    await waitFor(() => expect(onCreated).toHaveBeenCalledTimes(1));
    expect(bodies).toEqual([
      { project_id: 1, name: "Text export", format: "JSON", scope: { type: "selected", task_ids: [2] } },
    ]);
  } finally {
    component?.unmount();
    client.clear();
    globalThis.fetch = previousFetch;
    if (previousMode === null) localStorage.removeItem("mzs.api.mode");
    else localStorage.setItem("mzs.api.mode", previousMode);
    setLocale(previousLocale);
    resetMock();
  }
});

it("defaults ASR_MANIFEST media on and sends an explicit false when switched off", async () => {
  globalThis.ShadowRoot ??= window.ShadowRoot;
  const previousFetch = globalThis.fetch;
  const previousMode = localStorage.getItem("mzs.api.mode");
  const previousLocale = getLocale();
  const calls: RequestInit[] = [];
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const onCreated = mock(() => undefined);
  let component: ReturnType<typeof render> | undefined;
  try {
    localStorage.setItem("mzs.api.mode", "real");
    setLocale("en-US");
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith("/projects/45/delivery-formats")) {
        return Response.json({
          formats: [{ key: "ASR_MANIFEST", enabled: true, includes_media: true }],
        });
      }
      if (String(input).endsWith("/deliveries") && init?.method === "POST") {
        calls.push(init);
        return Response.json({ delivery: { id: "record", number: "DL-1" }, job: { id: "job" } }, { status: 202 });
      }
      throw new Error(`Unexpected request: ${input}`);
    }) as typeof globalThis.fetch;
    component = render(
      <QueryClientProvider client={client}>
        <DeliveryCreateModal
          selection={{ projectId: 45, projectTitle: "Audio", taskIds: [6] }}
          onClose={() => undefined}
          onCreated={onCreated}
        />
      </QueryClientProvider>,
    );
    const modal = screen.getByRole("dialog");
    const format = within(modal).getByRole("combobox", { name: /Export format/i });
    fireEvent.mouseDown(format);
    await userEvent.click(await screen.findByText("ASR_MANIFEST", { selector: ".ant-select-item-option-content" }));
    const media = await within(modal).findByRole("switch");
    expect(media.getAttribute("aria-checked")).toBe("true");
    fireEvent.click(media);
    expect(media.getAttribute("aria-checked")).toBe("false");
    await userEvent.type(within(modal).getByRole("textbox", { name: /Delivery name/i }), "Audio export");
    await userEvent.click(within(modal).getByRole("button", { name: "Create" }));
    await waitFor(() => expect(onCreated).toHaveBeenCalledTimes(1));
    expect(calls).toHaveLength(1);
    expect(JSON.parse(String(calls[0].body))).toEqual({
      project_id: 45,
      name: "Audio export",
      format: "ASR_MANIFEST",
      scope: { type: "selected", task_ids: [6] },
      include_media: false,
    });
  } finally {
    component?.unmount();
    client.clear();
    globalThis.fetch = previousFetch;
    if (previousMode === null) localStorage.removeItem("mzs.api.mode");
    else localStorage.setItem("mzs.api.mode", previousMode);
    setLocale(previousLocale);
    resetMock();
  }
});
