import type { Location } from "history";

export const DELIVERY_PATH = "/deliveries";
export const MAX_SELECTED_TASKS = 10000;
const DETAIL_PARAM = "deliveryId";

export type TaskListLocation = Pick<Location, "pathname" | "search" | "hash">;
export interface DeliveryLocationState {
  deliveryOpenedHere?: boolean;
  taskList?: TaskListLocation;
}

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
  return /^\/projects\/\d+(?:\/data)?\/?$/.test(location.pathname);
}

export function parseTaskIds(input: string) {
  const parts = input.split(/[,\s]+/).filter(Boolean);
  if (!parts.length || parts.some((part) => !/^\d+$/.test(part))) return undefined;
  const ids = [...new Set(parts.map(Number))];
  return ids.length <= MAX_SELECTED_TASKS && ids.every((id) => Number.isSafeInteger(id) && id > 0) ? ids : undefined;
}
