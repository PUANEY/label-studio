import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MzsAntProvider } from "../../ui/theme";
import { getLocale, setLocale } from "../../i18n";
import { PrelabelTriggerModal } from "./PrelabelTriggerModal";

const json = (body: unknown, status = 200) => Response.json(body, { status });
const policy = (version: number) => ({ enabled: true, version, display_threshold: 0.35, auto_accept: false });
const counts = (version: number, eligible: number) => ({
  total: 20,
  unlabeled: 15,
  unlabeled_without_prediction: 10,
  selected: 1,
  eligible,
  policy_version: version,
  model_version: "v1",
});
const submitButton = () => screen.getByTestId<HTMLButtonElement>("mzs-prelabel-submit");
const initialLocale = getLocale();
const realFetch = globalThis.fetch;

globalThis.ShadowRoot ??= window.ShadowRoot;

beforeEach(() => {
  window.localStorage.setItem("mzs.api.mode", "real");
  setLocale("en-US");
});
afterEach(() => {
  cleanup();
  globalThis.fetch = realFetch;
  window.localStorage.removeItem("mzs.api.mode");
  setLocale(initialLocale);
});

function mount(overrides: Partial<React.ComponentProps<typeof PrelabelTriggerModal>> = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const node = (props: typeof overrides) => (
    <QueryClientProvider client={client}>
      <MzsAntProvider>
        <PrelabelTriggerModal projectId={44} projectTitle="Project" open onOpenChange={() => undefined} {...props} />
      </MzsAntProvider>
    </QueryClientProvider>
  );
  const { rerender } = render(node(overrides));
  return (next: typeof overrides) => rerender(node(next));
}

it("invalidates an equal-size selection immediately and ignores out-of-order previews", async () => {
  const pending = new Map<number, (response: Response) => void>();
  globalThis.fetch = (async (input, init) => {
    if (String(input).endsWith("/prelabel-policy")) return json(policy(1));
    const body = JSON.parse(String(init?.body));
    if (!body.task_ids) return json(counts(1, 10));
    return new Promise<Response>((resolve) => pending.set(body.task_ids[0], resolve));
  }) as typeof fetch;
  const change = mount({ selectedTaskIds: [1] });
  await waitFor(() => expect(submitButton().disabled).toBe(false));
  fireEvent.click(screen.getByTestId("mzs-prelabel-scope-selected"));
  await waitFor(() => expect(pending.has(1)).toBe(true));
  change({ selectedTaskIds: [2] });
  expect(submitButton().disabled).toBe(true);
  await waitFor(() => expect(pending.has(2)).toBe(true));
  await act(async () => pending.get(2)!(json(counts(1, 0))));
  await act(async () => pending.get(1)!(json(counts(1, 1))));
  expect(screen.getByTestId("mzs-prelabel-eligible").textContent).toContain("0");
  expect(submitButton().disabled).toBe(true);
});

it("requires a refreshed preview before retrying a stale submit", async () => {
  const submitted: number[] = [];
  let version = 1;
  let finishRefresh: ((response: Response) => void) | undefined;
  globalThis.fetch = (async (input, init) => {
    const path = String(input);
    if (path.endsWith("/prelabel-policy")) return json(policy(version));
    if (path.endsWith("/preview")) {
      if (version === 1) return json(counts(1, 10));
      return new Promise<Response>((resolve) => {
        finishRefresh = resolve;
      });
    }
    submitted.push(JSON.parse(String(init?.body)).policy_version);
    if (version === 1) {
      version = 2;
      return json({ error: { code: "POLICY_VERSION_CHANGED", message: "Refresh" } }, 409);
    }
    return json({ id: "job", number: "PL-1" }, 202);
  }) as typeof fetch;
  mount();
  await waitFor(() => expect(submitButton().disabled).toBe(false));
  fireEvent.click(submitButton());
  await waitFor(() => expect(finishRefresh).toBeDefined());
  expect(submitButton().disabled).toBe(true);
  fireEvent.click(submitButton());
  expect(submitted).toEqual([1]);
  await act(async () => finishRefresh!(json(counts(2, 3))));
  await waitFor(() => expect(submitButton().disabled).toBe(false));
  fireEvent.click(submitButton());
  await waitFor(() => expect(submitted).toEqual([1, 2]));
});

it("previews only the current task and submits the manual single-task request", async () => {
  const requests: Array<[string, unknown]> = [];
  const onSubmitted = jest.fn();
  globalThis.fetch = (async (input, init) => {
    const path = String(input);
    if (path.endsWith("/prelabel-policy")) return json(policy(1));
    requests.push([new URL(path).pathname, JSON.parse(String(init?.body))]);
    return path.endsWith("/preview") ? json(counts(1, 1)) : json({ id: "job", number: "PL-1" }, 202);
  }) as typeof fetch;
  mount({ taskId: 7, onSubmitted });
  await waitFor(() => expect(submitButton().disabled).toBe(false));
  fireEvent.click(submitButton());
  await waitFor(() => expect(onSubmitted).toHaveBeenCalledWith("job"));
  expect(requests).toEqual([
    ["/api/mzs/v1/projects/44/prelabels/preview", { scope: "selected", task_ids: [7], overwrite: true }],
    ["/api/mzs/v1/projects/44/tasks/7/prelabels", { reason: "manual" }],
  ]);
});
