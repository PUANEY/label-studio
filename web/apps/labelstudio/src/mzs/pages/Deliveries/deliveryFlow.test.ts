import { createMemoryHistory } from "history";
import {
  closeDeliveryDetail,
  type DeliveryLocationState,
  deliveryIdFromSearch,
  deliverySearch,
  isTaskListLocation,
  openDeliveryDetail,
  parseTaskIds,
} from "./deliveryFlow";

describe("delivery navigation", () => {
  const id = "00000000-0000-4000-8000-000000000032";

  it("keeps list filters when opening and closing a detail and rejects invalid IDs", () => {
    const search = deliverySearch("?q=fruit&page=2", id);
    expect(deliveryIdFromSearch(search)).toBe(id);
    expect(deliverySearch(search)).toBe("?q=fruit&page=2");
    expect(deliveryIdFromSearch("?deliveryId=../jobs")).toBeUndefined();
  });

  it("preserves all list parameters and the hash across opening, Back, Forward and closing", () => {
    const list = "/deliveries?q=fruit&page=2#results";
    const history = createMemoryHistory<DeliveryLocationState>({
      initialEntries: ["/projects", list],
      initialIndex: 1,
    });
    openDeliveryDetail(history, id, history.location);
    expect(history.location.hash).toBe("#results");
    expect(history.location.search).toBe(`?q=fruit&page=2&deliveryId=${id}`);
    history.goBack();
    expect(history.createHref(history.location)).toBe(list);
    history.goForward();
    closeDeliveryDetail(history, history.location);
    expect(history.action).toBe("POP");
    expect(history.createHref(history.location)).toBe(list);
  });

  it("returns to the exact DM task URL on Back and falls back to replacing it after a reload", () => {
    const source = { pathname: "/projects/3/data", search: "?view=4&task=5&annotation=6", hash: "#row" };
    const history = createMemoryHistory<DeliveryLocationState>({ initialEntries: [source] });
    openDeliveryDetail(history, id, history.location, source);
    const detail = history.location;
    const reloaded = createMemoryHistory<DeliveryLocationState>({
      initialEntries: ["/projects", detail],
      initialIndex: 1,
    });
    closeDeliveryDetail(history, detail);
    expect(history.action).toBe("POP");
    expect(history.createHref(history.location)).toBe(history.createHref(source));
    closeDeliveryDetail(reloaded, reloaded.location);
    expect(reloaded.action).toBe("REPLACE");
    expect(reloaded.createHref(reloaded.location)).toBe(history.createHref(source));
  });

  it("closes a direct detail in place and ignores an invalid DM origin", () => {
    const detail = `/deliveries?q=fruit&deliveryId=${id}#results`;
    const history = createMemoryHistory<DeliveryLocationState>({ initialEntries: [detail] });
    closeDeliveryDetail(history, history.location);
    expect(history.action).toBe("REPLACE");
    expect(history.createHref(history.location)).toBe("/deliveries?q=fruit#results");
    const invalid = { pathname: "//example.com/projects/3/data", search: "?task=5", hash: "#row" };
    openDeliveryDetail(history, id, history.location, invalid);
    closeDeliveryDetail(history, history.location);
    expect(history.action).toBe("REPLACE");
    expect(history.createHref(history.location)).toBe("/deliveries");
  });

  it("limits the return address to a project task list and retains its search and hash", () => {
    expect(isTaskListLocation({ pathname: "/projects/3/data", search: "?view=4", hash: "#row" })).toBe(true);
    expect(isTaskListLocation({ pathname: "/projects/3/data/export" })).toBe(false);
    expect(isTaskListLocation({ pathname: "//foreign.example/projects/3/data" })).toBe(false);
  });
});

describe("explicit delivery task IDs", () => {
  it("accepts positive integer IDs and deduplicates them", () => {
    expect(parseTaskIds("12, 6\n12")).toEqual([12, 6]);
  });

  it("rejects the entire input on malformed IDs and enforces the default server limit", () => {
    expect(parseTaskIds("6 junk 7")).toBeUndefined();
    expect(parseTaskIds("1.2, 5")).toBeUndefined();
    expect(parseTaskIds(Array.from({ length: 10001 }, (_, index) => index + 1).join(","))).toBeUndefined();
  });
});
