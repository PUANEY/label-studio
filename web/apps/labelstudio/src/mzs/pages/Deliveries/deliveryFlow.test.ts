import { deliveryIdFromSearch, deliverySearch, isTaskListLocation, parseTaskIds } from "./deliveryFlow";

describe("delivery navigation", () => {
  const id = "00000000-0000-4000-8000-000000000032";

  it("keeps list filters when opening and closing a detail and rejects invalid IDs", () => {
    const search = deliverySearch("?q=fruit&page=2", id);
    expect(deliveryIdFromSearch(search)).toBe(id);
    expect(deliverySearch(search)).toBe("?q=fruit&page=2");
    expect(deliveryIdFromSearch("?deliveryId=../jobs")).toBeUndefined();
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
