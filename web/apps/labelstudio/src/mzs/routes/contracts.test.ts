import { ROUTES } from "../access/catalog";
import { mzsRoutes } from "./index";
import { readProjectSettingsQuery, writeProjectSettingsQuery } from "./settingsQuery";

it("generates the existing project deep links", () => {
  expect(mzsRoutes.project(42)).toBe("/projects/42");
  expect(mzsRoutes.projectData(42, 12)).toBe("/projects/42/data?task=12");
  expect(mzsRoutes.projectImport(42)).toBe("/projects/42/data/import");
  expect(mzsRoutes.projectExport(42)).toBe("/projects/42/data/export");
  expect(mzsRoutes.projectSettings(42)).toBe("/projects/42/settings");
  expect(mzsRoutes.projectSettings(42, "storage", "?open=source")).toBe("/projects/42/settings/storage?open=source");
  for (const tab of ["labeling", "annotation", "ml", "predictions", "webhooks", "danger-zone"] as const) {
    expect(mzsRoutes.projectSettings(42, tab)).toBe(`/projects/42/settings/${tab}`);
  }
});

it("matches the existing menu catalog route keys", () => {
  for (const key of [
    "home",
    "projects",
    "models",
    "deliveries",
    "system_users",
    "system_roles",
    "system_menus",
  ] as const) {
    expect(mzsRoutes[key]()).toBe(ROUTES[key].path);
  }
});

it("opens, switches and clears settings without dropping list query values", () => {
  const list = "?page=2&filter=one&filter=two";
  const modal = writeProjectSettingsQuery(list, { projectId: 42, tab: "prelabel" });
  expect(modal).toBe(`${list}&settingsProjectId=42&settingsTab=prelabel`);
  expect(readProjectSettingsQuery(modal)).toEqual({ projectId: 42, tab: "prelabel" });
  const switched = writeProjectSettingsQuery(modal, { projectId: 17 });
  expect(readProjectSettingsQuery(switched)).toEqual({ projectId: 17 });
  expect(writeProjectSettingsQuery(switched, null)).toBe(list);
  expect(writeProjectSettingsQuery("?settingsProjectId=42&settingsTab=prelabel", null)).toBe("");
});

it("ignores malformed and ambiguous project selector values", () => {
  for (const bad of ["0", "-2", "1.5", "1e2", "%2042", "9007199254740992", "42&settingsProjectId=7"]) {
    expect(readProjectSettingsQuery(`?settingsProjectId=${bad}`)).toBeNull();
  }
  expect(readProjectSettingsQuery("?settingsTab=general")).toBeNull();
  expect(writeProjectSettingsQuery("", { projectId: 0 })).toBe("");
});
