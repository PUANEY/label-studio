/**
 * mock 服务的契约行为测试：权限、状态码、版本与幂等、最后管理员保护、菜单约束、统计口径。
 * 断言对应 docs/maizhishu/contracts（openapi.yaml + jobs-and-errors.md），后端接通后应保持一致。
 */

import { MzsApiError } from "../client";
import { mockServer } from "./store";

const call = <T>(method: string, path: string, options: Parameters<typeof mockServer.handle>[2] = {}) =>
  mockServer.handle<T>(method, path, options);

const expectApiError = async (promise: Promise<unknown>, status: number, code: string) => {
  try {
    await promise;
    throw new Error(`expected ${status} ${code} but the call succeeded`);
  } catch (error) {
    expect(error).toBeInstanceOf(MzsApiError);
    expect((error as MzsApiError).status).toBe(status);
    expect((error as MzsApiError).code).toBe(code);
  }
};

describe("mzs mock server", () => {
  beforeEach(() => {
    mockServer.reset();
  });

  it("returns full permissions and the default menu for an admin member", async () => {
    const { data } = await call<{
      permissions: string[];
      menu_tree: { key: string; type: string; parent_id: number | null }[];
    }>("GET", "/me/access");

    expect(data.permissions).toContain("system.users.manage");
    expect(data.menu_tree.map((node) => node.key)).toContain("system_users");

    const directories = Object.fromEntries(
      data.menu_tree.filter((node) => node.type === "directory").map((node) => [node.key, node]),
    );
    expect(Object.keys(directories)).toEqual(
      expect.arrayContaining(["data", "model_management", "delivery_management"]),
    );
    expect(data.menu_tree.find((node) => node.key === "projects")?.parent_id).toBe(directories.data.id);
    expect(data.menu_tree.find((node) => node.key === "models")?.parent_id).toBe(directories.model_management.id);
    expect(data.menu_tree.find((node) => node.key === "deliveries")?.parent_id).toBe(
      directories.delivery_management.id,
    );
  });

  it("returns no permissions and no menu when no role is assigned", async () => {
    mockServer.setScenario("noaccess");
    const { data } = await call<{ permissions: string[]; menu_tree: unknown[] }>("GET", "/me/access");

    expect(data.permissions).toEqual([]);
    expect(data.menu_tree).toEqual([]);
    await expectApiError(call("GET", "/overview"), 403, "PERMISSION_DENIED");
  });

  it("hides system pages from an annotator", async () => {
    mockServer.setScenario("annotator");
    const { data } = await call<{ permissions: string[]; menu_tree: { key: string }[] }>("GET", "/me/access");

    expect(data.permissions).toContain("annotations.create");
    expect(data.permissions).not.toContain("system.users.manage");
    expect(data.menu_tree.map((node) => node.key)).not.toContain("system_users");
    await expectApiError(call("GET", "/system/users"), 403, "PERMISSION_DENIED");
  });

  it("reports empty data without faking a completion rate", async () => {
    mockServer.setScenario("empty");
    const { data } = await call<{ project_count: number; completion_rate: number | null; trend: unknown[] }>(
      "GET",
      "/overview",
    );

    expect(data.project_count).toBe(0);
    expect(data.completion_rate).toBeNull();
    expect(data.trend).toHaveLength(14);
  });

  it("keeps unknown storage unknown", async () => {
    mockServer.setScenario("no_storage");
    const { data } = await call<{ storage: { bytes: number | null; coverage: string } }>("GET", "/overview");

    expect(data.storage.bytes).toBeNull();
    expect(data.storage.coverage).toBe("unavailable");
  });

  it("surfaces a failure for every endpoint in the error scenario", async () => {
    mockServer.setScenario("error");
    await expectApiError(call("GET", "/me/access"), 503, "PERSISTENCE_UNAVAILABLE");
  });

  it("protects the last active administrator", async () => {
    await expectApiError(call("DELETE", "/system/users/13", { ifMatch: 1 }), 409, "LAST_ADMIN_REQUIRED");
    await expectApiError(
      call("PATCH", "/system/users/13", { body: { role_ids: [] }, ifMatch: 1 }),
      409,
      "LAST_ADMIN_REQUIRED",
    );
  });

  it("rejects stale versions and replays identical idempotent requests", async () => {
    await expectApiError(
      call("PATCH", "/system/users/11", { body: { enabled: false }, ifMatch: 99 }),
      409,
      "VERSION_CONFLICT",
    );

    const first = await call<{ member_id: number }>("POST", "/system/users", {
      body: { email: "new.user@mzs.local", display_name: "新用户" },
      idempotencyKey: "key-1",
    });
    const replay = await call<{ member_id: number }>("POST", "/system/users", {
      body: { email: "new.user@mzs.local", display_name: "新用户" },
      idempotencyKey: "key-1",
    });

    expect(replay.status).toBe(first.status);
    expect(replay.data.member_id).toBe(first.data.member_id);

    await expectApiError(
      call("POST", "/system/users", { body: { email: "other@mzs.local" }, idempotencyKey: "key-1" }),
      409,
      "IDEMPOTENCY_CONFLICT",
    );
  });

  it("protects built-in roles", async () => {
    await expectApiError(call("DELETE", "/system/roles/1", { ifMatch: 1 }), 409, "SYSTEM_ROLE_PROTECTED");
    await expectApiError(
      call("PATCH", "/system/roles/2", { body: { enabled: false }, ifMatch: 1 }),
      409,
      "SYSTEM_ROLE_PROTECTED",
    );
  });

  it("rejects deleting a role that still has members", async () => {
    const { data: role } = await call<{ id: number }>("POST", "/system/roles", {
      body: { key: "in_use", name: "In use" },
    });
    const { data: users } = await call<{ results: { member_id: number; role_ids: number[]; version: number }[] }>(
      "GET",
      "/system/users",
      { params: { page_size: 100 } },
    );
    const member = users.results.find((item) => item.member_id !== 11) ?? users.results[0];
    await call("PATCH", `/system/users/${member.member_id}`, {
      ifMatch: member.version,
      body: { role_ids: [...member.role_ids, role.id] },
    });
    await expectApiError(call("DELETE", `/system/roles/${role.id}`, { ifMatch: 1 }), 409, "ROLE_HAS_MEMBERS");
  });

  it("validates menu writes against the static whitelists", async () => {
    await expectApiError(
      call("POST", "/system/menus", {
        body: {
          type: "page",
          key: "bad",
          parent_id: null,
          title_zh: "坏页面",
          title_en: "Bad",
          route_key: "https://evil.example",
          permission: null,
          order: 100,
        },
      }),
      400,
      "INVALID_PARAMETER",
    );
    await expectApiError(
      call("POST", "/system/menus", {
        body: {
          type: "button",
          key: "bad2",
          parent_id: null,
          title_zh: "坏按钮",
          title_en: "Bad",
          route_key: null,
          permission: "not.a.permission",
          order: 100,
        },
      }),
      400,
      "INVALID_PARAMETER",
    );

    // 非空父节点必须先清空子项。
    const directory = await call<{ id: number }>("POST", "/system/menus", {
      body: {
        type: "directory",
        key: "test_dir",
        parent_id: null,
        title_zh: "测试目录",
        title_en: "Test directory",
        route_key: null,
        permission: null,
        order: 500,
      },
    });
    const child = await call<{ id: number }>("POST", "/system/menus", {
      body: {
        type: "button",
        key: "test_dir.action",
        parent_id: directory.data.id,
        title_zh: "测试按钮",
        title_en: "Test action",
        route_key: null,
        permission: null,
        order: 501,
      },
    });

    await expectApiError(call("DELETE", `/system/menus/${directory.data.id}`, { ifMatch: 1 }), 409, "MENU_NOT_EMPTY");
    expect((await call("DELETE", `/system/menus/${child.data.id}`, { ifMatch: 1 })).status).toBe(204);
    expect((await call("DELETE", `/system/menus/${directory.data.id}`, { ifMatch: 1 })).status).toBe(204);
  });

  it("protects built-in menus from deletion and disabling", async () => {
    await expectApiError(call("DELETE", "/system/menus/1", { ifMatch: 1 }), 409, "SYSTEM_MENU_PROTECTED");
    await expectApiError(
      call("PATCH", "/system/menus/1", { body: { enabled: false }, ifMatch: 1 }),
      409,
      "SYSTEM_MENU_PROTECTED",
    );
  });

  it("only accepts whitelisted permission codes on role assignment", async () => {
    await expectApiError(
      call("PUT", "/system/roles/2/permissions", {
        body: { permission_codes: ["projects.view", "root.all"] },
        ifMatch: 1,
      }),
      400,
      "INVALID_PARAMETER",
    );

    const { data } = await call<{ permission_codes: string[] }>("PUT", "/system/roles/2/permissions", {
      body: { permission_codes: ["projects.view", "tasks.view"] },
      ifMatch: 1,
    });

    expect(data.permission_codes).toEqual(["projects.view", "tasks.view"]);
  });
});
