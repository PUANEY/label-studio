import type { History, Location } from "history";

export const DELIVERY_PATH = "/deliveries";
export const MAX_SELECTED_TASKS = 10000;
const DETAIL_PARAM = "deliveryId";

export type TaskListLocation = Pick<Location, "pathname" | "search" | "hash">;
export interface DeliveryLocationState {
  origin?:
    | { kind: "list"; historyId: string; deliveryId: string }
    | { kind: "dm"; historyId: string; deliveryId: string; taskList: TaskListLocation };
}

// A marker survives Back/Forward within the same history instance. On a full
// reload, a validated DM address is available even though the marker is stale.
const knownHistories = new WeakMap<History<DeliveryLocationState>, string>();

export function deliveryIdFromSearch(search: string) {
  const id = new URLSearchParams(search).get(DETAIL_PARAM);
  return id && /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id) ? id : undefined;
}

export function deliverySearch(search: string, id?: string) {
  const params = new URLSearchParams(search);
  if (id) params.set(DETAIL_PARAM, id);
  else params.delete(DETAIL_PARAM);
  const encoded = params.toString();
  return encoded ? `?${encoded}` : "";
}

export function isTaskListLocation(location: Pick<Location, "pathname"> & Partial<TaskListLocation>) {
  return (
    typeof location.pathname === "string" &&
    /^\/projects\/\d+(?:\/data)?\/?$/.test(location.pathname) &&
    (location.search === undefined || location.search === "" || /^\?/.test(location.search)) &&
    (location.hash === undefined || location.hash === "" || /^#/.test(location.hash))
  );
}

export function deliveryTaskList(location: Location<DeliveryLocationState>) {
  const origin = location.state?.origin;
  if (origin?.kind === "dm" && origin.deliveryId === deliveryIdFromSearch(location.search)) {
    if (origin.taskList && isTaskListLocation(origin.taskList)) return origin.taskList;
  }
  return undefined;
}

export function openDeliveryDetail(
  history: History<DeliveryLocationState>,
  id: string,
  from: Location<DeliveryLocationState>,
  taskList?: TaskListLocation,
) {
  let historyId = knownHistories.get(history);
  if (!historyId) {
    historyId = crypto.randomUUID();
    knownHistories.set(history, historyId);
  }
  const origin = taskList
    ? isTaskListLocation(taskList)
      ? ({ kind: "dm", historyId, deliveryId: id, taskList } as const)
      : undefined
    : ({ kind: "list", historyId, deliveryId: id } as const);
  history.push({
    pathname: DELIVERY_PATH,
    search: deliverySearch(taskList ? "" : from.search, id),
    hash: taskList ? "" : from.hash,
    state: { origin },
  });
}

export function closeDeliveryDetail(
  history: History<DeliveryLocationState>,
  location: Location<DeliveryLocationState>,
) {
  const origin = location.state?.origin;
  const taskList = deliveryTaskList(location);
  if (
    origin?.historyId &&
    origin.historyId === knownHistories.get(history) &&
    origin.deliveryId === deliveryIdFromSearch(location.search) &&
    (origin.kind === "list" || taskList)
  ) {
    history.goBack();
  } else if (taskList) {
    history.replace(taskList);
  } else {
    history.replace({
      pathname: location.pathname,
      search: deliverySearch(location.search),
      hash: location.hash,
    });
  }
}

export function parseTaskIds(input: string) {
  const parts = input.split(/[,\s]+/).filter(Boolean);
  if (!parts.length || parts.some((part) => !/^\d+$/.test(part))) return undefined;
  const ids = [...new Set(parts.map(Number))];
  return ids.length <= MAX_SELECTED_TASKS && ids.every((id) => Number.isSafeInteger(id) && id > 0) ? ids : undefined;
}
