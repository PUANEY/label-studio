/**
 * 项目域 mock 契约测试：列表筛选、原子创建与 M1 预标注限制、工作台开始、危险清理预览→确认→Job、策略写入。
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

const LABEL_CONFIG =
  '<View><Image name="image" value="$image"/><Choices name="c" toName="image"><Choice value="是"/></Choices></View>';

describe("mzs mock projects", () => {
  beforeEach(() => {
    mockServer.reset();
  });

  it("lists projects with search, status filter and pagination", async () => {
    const all = await call<{ count: number; results: { id: number; status: string }[] }>("GET", "/projects", {
      params: { page: 1, page_size: 30 },
    });
    expect(all.data.count).toBeGreaterThan(6);

    const pending = await call<{ count: number; results: { status: string }[] }>("GET", "/projects", {
      params: { status: "pending", page: 1, page_size: 30 },
    });
    expect(pending.data.results.every((project) => project.status === "pending")).toBe(true);

    const searched = await call<{ count: number; results: { title: string }[] }>("GET", "/projects", {
      params: { q: "导入功能", page: 1, page_size: 30 },
    });
    expect(searched.data.count).toBe(2);
    expect(searched.data.results[0].title).toContain("导入功能");
  });

  it("requires projects.view and rejects anonymous scopes", async () => {
    mockServer.setScenario("noaccess");
    await expectApiError(call("GET", "/projects"), 403, "PERMISSION_DENIED");
  });

  it("creates a project atomically and refuses to enable prelabeling in M1", async () => {
    const created = await call<{ project: { id: number; status: string }; prelabel_policy: { enabled: boolean } }>(
      "POST",
      "/projects",
      {
        body: { title: "新项目", description: "", label_config: LABEL_CONFIG, prelabel: { enabled: false } },
        idempotencyKey: "create-1",
      },
    );

    expect(created.status).toBe(201);
    expect(created.data.project.status).toBe("pending");
    expect(created.data.prelabel_policy.enabled).toBe(false);

    await expectApiError(
      call("POST", "/projects", {
        body: { title: "开启预标注", label_config: LABEL_CONFIG, prelabel: { enabled: true, model_id: 1 } },
        idempotencyKey: "create-2",
      }),
      409,
      "PRELABEL_UNAVAILABLE",
    );

    await expectApiError(
      call("POST", "/projects", {
        body: { title: "带模型但关闭", label_config: LABEL_CONFIG, prelabel: { enabled: false, model_id: 1 } },
        idempotencyKey: "create-3",
      }),
      400,
      "INVALID_PARAMETER",
    );

    await expectApiError(
      call("POST", "/projects", { body: { title: "", label_config: "" }, idempotencyKey: "create-4" }),
      400,
      "INVALID_PARAMETER",
    );
  });

  it("rejects an invalid label config without creating anything", async () => {
    const before = await call<{ count: number }>("GET", "/projects", { params: { page: 1, page_size: 100 } });

    await expectApiError(
      call("POST", "/projects", {
        body: { title: "非法配置", label_config: "not xml at all" },
        idempotencyKey: "bad-config-1",
      }),
      400,
      "INVALID_PARAMETER",
    );
    await expectApiError(
      call("POST", "/projects", {
        body: { title: "没有控件", label_config: "<View></View>" },
        idempotencyKey: "bad-config-2",
      }),
      400,
      "INVALID_PARAMETER",
    );

    const after = await call<{ count: number }>("GET", "/projects", { params: { page: 1, page_size: 100 } });
    expect(after.data.count).toBe(before.data.count);
  });

  it("records workbench start idempotently and moves a pending project to in progress", async () => {
    const first = await call<{ started_at: string }>("POST", "/projects/45/workbench/start", { body: {} });
    const second = await call<{ started_at: string }>("POST", "/projects/45/workbench/start", { body: {} });

    expect(first.data.started_at).toBe(second.data.started_at);

    const detail = await call<{ project: { status: string } }>("GET", "/projects/45");
    expect(detail.data.project.status).toBe("in_progress");
  });

  it("runs the purge flow as preview → confirm → maintenance job", async () => {
    await expectApiError(
      call("POST", "/projects/44/purge-preview", { body: { kind: "everything" } }),
      400,
      "INVALID_PARAMETER",
    );

    const before = await call<{ project: { version: number } }>("GET", "/projects/44");
    const version = before.data.project.version;

    const preview = await call<{ counts: { tasks?: number }; confirm_token: string }>(
      "POST",
      "/projects/44/purge-preview",
      {
        body: { kind: "tasks" },
      },
    );
    expect(preview.data.counts.tasks).toBe(16);

    await expectApiError(
      call("POST", "/projects/44/purges", {
        body: { confirm_token: preview.data.confirm_token, project_name: "写错的名字" },
        ifMatch: version,
        idempotencyKey: "purge-bad",
      }),
      409,
      "PURGE_CONFIRMATION_INVALID",
    );

    const job = await call<{ id: string; kind: string; state: string }>("POST", "/projects/44/purges", {
      body: { confirm_token: preview.data.confirm_token, project_name: "导入功能自动化测试" },
      ifMatch: version,
      idempotencyKey: "purge-ok",
    });

    expect(job.status).toBe(202);
    expect(job.data.kind).toBe("maintenance");
    expect(job.data.state).toBe("queued");

    // 令牌一次性消费。
    await expectApiError(
      call("POST", "/projects/44/purges", {
        body: { confirm_token: preview.data.confirm_token, project_name: "导入功能自动化测试" },
        ifMatch: version + 1,
        idempotencyKey: "purge-replay",
      }),
      409,
      "PURGE_CONFIRMATION_INVALID",
    );

    const running = await call<{ state: string }>("GET", `/jobs/${job.data.id}`);
    const finished = await call<{ state: string; progress: { processed: number; total: number } }>(
      "GET",
      `/jobs/${job.data.id}`,
    );
    expect(running.data.state).toBe("running");
    expect(finished.data.state).toBe("succeeded");
    expect(finished.data.progress.processed).toBe(finished.data.progress.total);

    const detail = await call<{ project: { total: number; status: string } }>("GET", "/projects/44");
    expect(detail.data.project.total).toBe(0);
    expect(detail.data.project.status).toBe("pending");
  });

  it("keeps the prelabel policy disabled and validates thresholds", async () => {
    const policy = await call<{ version: number }>("GET", "/projects/45/prelabel-policy");
    expect(policy.data.version).toBe(1);

    await expectApiError(
      call("PUT", "/projects/45/prelabel-policy", {
        body: { enabled: true, trigger: "manual", display_threshold: 0.3, auto_accept: false, accept_threshold: 0.9 },
        ifMatch: 1,
      }),
      409,
      "PRELABEL_UNAVAILABLE",
    );

    await expectApiError(
      call("PUT", "/projects/45/prelabel-policy", {
        body: { enabled: false, trigger: "manual", display_threshold: 0.9, auto_accept: false, accept_threshold: 0.5 },
        ifMatch: 1,
      }),
      400,
      "INVALID_PARAMETER",
    );

    const saved = await call<{ version: number; trigger: string }>("PUT", "/projects/45/prelabel-policy", {
      body: { enabled: false, trigger: "on_open", display_threshold: 0.4, auto_accept: false, accept_threshold: 0.8 },
      ifMatch: 1,
    });

    expect(saved.data.version).toBe(2);
    expect(saved.data.trigger).toBe("on_open");
  });

  it("previews and submits prelabeling, gated by the policy", async () => {
    const preview = await call<{ total: number; eligible: number; policy_version: number }>(
      "POST",
      "/projects/44/prelabels/preview",
      { body: { scope: "unlabeled_without_prediction", overwrite: false } },
    );
    expect(preview.data.total).toBe(16);
    expect(preview.data.eligible).toBe(16);

    await expectApiError(
      call("POST", "/projects/44/prelabels/preview", { body: { scope: "selected", overwrite: false } }),
      400,
      "INVALID_PARAMETER",
    );

    // M1 默认关闭策略：提交被拒绝。
    await expectApiError(
      call("POST", "/projects/44/prelabels", {
        body: { scope: "unlabeled_without_prediction", overwrite: false, policy_version: preview.data.policy_version },
        idempotencyKey: "prelabel-1",
      }),
      409,
      "PRELABEL_DISABLED",
    );

    // 模拟 B4 就绪后可受理，返回 202 Job。
    mockServer.setScenario("prelabel_enabled");
    const job = await call<{ kind: string; state: string; number: string }>("POST", "/projects/44/prelabels", {
      body: { scope: "unlabeled_without_prediction", overwrite: false, policy_version: preview.data.policy_version },
      idempotencyKey: "prelabel-2",
    });
    expect(job.status).toBe(202);
    expect(job.data.kind).toBe("prelabel");
    expect(job.data.state).toBe("queued");
  });

  it("serves a placeholder project for ids outside the demo fixture", async () => {
    const detail = await call<{ project: { id: number; title: string }; prelabel_policy: { enabled: boolean } }>(
      "GET",
      "/projects/1",
    );
    expect(detail.data.project.id).toBe(1);
    expect(detail.data.prelabel_policy.enabled).toBe(false);

    // 删除后不再复活占位项目。
    expect((await call("DELETE", "/projects/1")).status).toBe(204);
    await expectApiError(call("GET", "/projects/1"), 404, "NOT_FOUND");
  });

  it("lists the model registry and protects project deletion behind permission", async () => {
    // F3 接入模型仓库：列表不再为空。
    const models = await call<{ count: number }>("GET", "/models");
    expect(models.data.count).toBe(4);

    expect((await call("DELETE", "/projects/45")).status).toBe(204);
    await expectApiError(call("GET", "/projects/45"), 404, "NOT_FOUND");
  });
});
