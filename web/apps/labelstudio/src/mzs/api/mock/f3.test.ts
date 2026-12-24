/**
 * mock 服务对 F3 三个域的契约行为：模型仓库、数据集交付、任务中心。
 * 断言对应 docs/maizhishu/contracts（openapi.yaml + jobs-and-errors.md）。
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

interface MockModel {
  id: number;
  name: string;
  endpoint?: string;
  adapter: string;
  health: string;
  enabled: boolean;
  bound_project_count: number;
  version: number;
}

interface MockJob {
  id: string;
  number: string;
  kind: string;
  state: string;
  allowed_actions: string[];
  snapshot_status?: string;
}

describe("mzs mock server · 模型仓库", () => {
  beforeEach(() => {
    mockServer.reset();
  });

  it("returns the endpoint only for members who may manage models", async () => {
    const admin = await call<{ results: MockModel[] }>("GET", "/models");
    expect(admin.data.results[0].endpoint).toBeTruthy();

    mockServer.setScenario("manager");
    const manager = await call<{ results: MockModel[] }>("GET", "/models");
    expect(manager.data.results[0].endpoint).toBeUndefined();
    expect(manager.data.results).toHaveLength(4);
  });

  it("filters the model list by keyword, adapter and status", async () => {
    const byAdapter = await call<{ results: MockModel[] }>("GET", "/models", { params: { adapter: "ls_ml" } });
    expect(byAdapter.data.results.every((model) => model.adapter === "ls_ml")).toBe(true);

    const byStatus = await call<{ results: MockModel[] }>("GET", "/models", { params: { status: "disabled" } });
    expect(byStatus.data.results.every((model) => !model.enabled)).toBe(true);

    const byKeyword = await call<{ results: MockModel[] }>("GET", "/models", { params: { q: "YOLOv11n" } });
    expect(byKeyword.data.results.length).toBe(2);

    const byEndpoint = await call<{ results: MockModel[] }>("GET", "/models", { params: { q: "127.0.0.1:9091" } });
    expect(byEndpoint.data.results.length).toBe(1);

    mockServer.setScenario("manager");
    const managerEndpointSearch = await call<{ results: MockModel[] }>("GET", "/models", {
      params: { q: "127.0.0.1:9091" },
    });
    expect(managerEndpointSearch.data.results).toHaveLength(0);
  });

  it("protects a bound model from deletion but allows disabling it", async () => {
    await expectApiError(call("DELETE", "/models/11", { ifMatch: 3 }), 409, "MODEL_BOUND");

    const disabled = await call<MockModel>("PATCH", "/models/11", {
      body: { enabled: false },
      ifMatch: 3,
    });
    expect(disabled.data.enabled).toBe(false);
  });

  it("accepts a new model and runs a connectivity check", async () => {
    const created = await call<MockModel>("POST", "/models", {
      body: {
        name: "新接入模型",
        endpoint: "http://127.0.0.1:9100",
        adapter: "native_v1",
        model_key: "demo",
        enabled: true,
      },
      idempotencyKey: "model-create-1",
    });
    expect(created.status).toBe(201);

    const accepted = await call<{ check_id: string }>("POST", `/models/${created.data.id}/checks`, {
      idempotencyKey: "model-check-1",
    });
    expect(accepted.status).toBe(202);

    const report = await call<{ status: string }>("GET", `/models/${created.data.id}/checks/${accepted.data.check_id}`);
    expect(report.data.status).toBe("succeeded");
  });

  it("reports compatibility against the project label config", async () => {
    const compatible = await call<{ compatible: boolean }>("POST", "/models/11/compatibility", {
      body: { project_id: 45 },
    });
    expect(compatible.data.compatible).toBe(true);

    const incompatible = await call<{ compatible: boolean; issues: unknown[] }>("POST", "/models/13/compatibility", {
      body: { project_id: 45 },
    });
    expect(incompatible.data.compatible).toBe(false);
    expect(incompatible.data.issues.length).toBeGreaterThan(0);
  });

  it("binds and unbinds a model to a project", async () => {
    const bound = await call<{ model_id: number }>("PUT", "/projects/45/model-binding", {
      body: { model_id: 11, label_map: { 车辆: "car" }, expected_endpoint_revision: 3 },
    });
    expect(bound.data.model_id).toBe(11);

    const unbound = await call<null>("PUT", "/projects/45/model-binding", { body: { model_id: null } });
    expect(unbound.data).toBeNull();
  });
});

describe("mzs mock server · 数据集交付", () => {
  beforeEach(() => {
    mockServer.reset();
  });

  it("lists deliveries with the project filter", async () => {
    const all = await call<{ results: { number: string }[] }>("GET", "/deliveries");
    expect(all.data.results.length).toBe(6);

    const scoped = await call<{ results: { project_id: number }[] }>("GET", "/deliveries", {
      params: { project_id: 40 },
    });
    expect(scoped.data.results.every((item) => item.project_id === 40)).toBe(true);
  });

  it("filters deliveries by keyword, format and status", async () => {
    const byStatus = await call<{ results: { status: string }[] }>("GET", "/deliveries", {
      params: { status: "succeeded" },
    });
    expect(byStatus.data.results.length).toBeGreaterThan(0);
    expect(byStatus.data.results.every((item) => item.status === "succeeded")).toBe(true);

    const byFormat = await call<{ results: { format: string }[] }>("GET", "/deliveries", {
      params: { format: "ASR_MANIFEST" },
    });
    expect(byFormat.data.results.length).toBeGreaterThan(0);
    expect(byFormat.data.results.every((item) => item.format === "ASR_MANIFEST")).toBe(true);

    const byKeyword = await call<{ results: { number: string }[] }>("GET", "/deliveries", {
      params: { q: "verify3-YOLO" },
    });
    expect(byKeyword.data.results.map((item) => item.number)).toEqual(["DL-030"]);
  });

  it("cancels a running delivery, blocks its download, and retries it into the queue", async () => {
    const id = "00000000-0000-4000-8000-000000000029";
    const canceled = await call<MockJob>("POST", `/jobs/${id}/actions`, {
      body: { action: "cancel" },
      ifMatch: 2,
    });
    expect(canceled.data.state).toBe("canceled");
    const detail = await call<{ status: string; package?: unknown }>("GET", `/deliveries/${id}`);
    expect(detail.data.status).toBe("canceled");
    expect(detail.data.package).toBeUndefined();
    await expectApiError(mockServer.downloadFile(`/api/mzs/v1/deliveries/${id}/files/package`), 404, "NOT_FOUND");

    const retried = await call<MockJob>("POST", `/jobs/${id}/actions`, {
      body: { action: "retry" },
      ifMatch: 3,
      idempotencyKey: "retry-canceled",
    });
    expect(retried.status).toBe(202);
    expect(retried.data.state).toBe("queued");
  });

  it("requires deliveries.download and a published attempt for download", async () => {
    mockServer.setScenario("annotator");
    await expectApiError(
      mockServer.downloadFile("/api/mzs/v1/deliveries/00000000-0000-4000-8000-000000000032/files/manifest"),
      403,
      "PERMISSION_DENIED",
    );
  });

  it("rejects a format the project cannot export", async () => {
    await expectApiError(
      call("POST", "/deliveries", {
        body: { project_id: 45, name: "bad", format: "ASR_MANIFEST", scope: { type: "all" } },
        idempotencyKey: "delivery-bad-1",
      }),
      422,
      "UNSUPPORTED_FORMAT",
    );
  });

  it("accepts a delivery and reports its job", async () => {
    const accepted = await call<{ delivery: { number: string }; job: MockJob }>("POST", "/deliveries", {
      body: { project_id: 45, name: "新交付", format: "YOLO", scope: { type: "all" } },
      idempotencyKey: "delivery-new-1",
    });

    expect(accepted.status).toBe(202);
    expect(accepted.data.delivery.number).toBe("DL-033");
    expect(accepted.data.job.kind).toBe("delivery");
    expect(accepted.data.job.snapshot_status).toBe("not_captured");
  });

  it("only deletes terminal deliveries and serves published artifacts", async () => {
    await expectApiError(call("DELETE", "/deliveries/00000000-0000-4000-8000-000000000029"), 409, "INVALID_JOB_STATE");

    const removed = await call<null>("DELETE", "/deliveries/00000000-0000-4000-8000-000000000032", {
      idempotencyKey: "delivery-delete-1",
    });
    expect(removed.status).toBe(204);

    const file = await mockServer.downloadFile(
      "/api/mzs/v1/deliveries/00000000-0000-4000-8000-000000000031/files/manifest",
    );
    expect(file?.filename).toBe("DL-031-manifest.json");
    expect(file?.bytes.length).toBeGreaterThan(0);

    // 未发布的产物不可下载。
    await expectApiError(
      mockServer.downloadFile("/api/mzs/v1/deliveries/00000000-0000-4000-8000-000000000029/files/package"),
      404,
      "NOT_FOUND",
    );
  });
});

describe("mzs mock server · 任务中心", () => {
  beforeEach(() => {
    mockServer.reset();
  });

  it("hides maintenance jobs unless the purge permission is granted", async () => {
    const business = await call<{ results: MockJob[] }>("GET", "/jobs");
    expect(business.data.results.every((job) => job.kind !== "maintenance")).toBe(true);

    const maintenance = await call<{ results: MockJob[] }>("GET", "/jobs", { params: { kind: "maintenance" } });
    expect(maintenance.data.results).toHaveLength(1);
    expect(maintenance.data.results[0].number).toBe("MT-031");
  });

  it("blocks job reads and actions without jobs.view", async () => {
    mockServer.setScenario("annotator");
    await expectApiError(call("GET", "/jobs"), 403, "PERMISSION_DENIED");
    await expectApiError(
      call("POST", "/jobs/00000000-0000-4000-8000-000000000011/actions", { body: { action: "pause" } }),
      403,
      "PERMISSION_DENIED",
    );
  });

  it("refuses actions outside the job state", async () => {
    await expectApiError(
      call("POST", "/jobs/00000000-0000-4000-8000-000000000029/actions", { body: { action: "pause" } }),
      409,
      "INVALID_JOB_STATE",
    );
    await expectApiError(
      call("POST", "/jobs/00000000-0000-4000-8000-000000000032/actions", {
        body: { action: "retry" },
        idempotencyKey: "job-retry-succeeded",
      }),
      409,
      "INVALID_JOB_STATE",
    );
  });

  it("only allows the actions the job exposes", async () => {
    await expectApiError(
      call("POST", "/jobs/00000000-0000-4000-8000-000000000013/actions", { body: { action: "retry" } }),
      409,
      "INVALID_JOB_STATE",
    );

    const resumed = await call<MockJob>("POST", "/jobs/00000000-0000-4000-8000-000000000013/actions", {
      body: { action: "resume" },
    });
    expect(resumed.data.state).toBe("queued");
  });

  it("refuses to retry a delivery whose snapshot expired", async () => {
    await expectApiError(
      call("POST", "/jobs/00000000-0000-4000-8000-000000000028/actions", {
        body: { action: "retry" },
        idempotencyKey: "job-retry-1",
      }),
      409,
      "SNAPSHOT_EXPIRED",
    );
  });

  it("requires an idempotency key for a retry", async () => {
    await expectApiError(
      call("POST", "/jobs/00000000-0000-4000-8000-000000000012/actions", { body: { action: "retry" } }),
      400,
      "INVALID_PARAMETER",
    );
  });

  it("dismisses terminal jobs for the current user only", async () => {
    const before = await call<{ results: MockJob[] }>("GET", "/jobs");
    const terminal = before.data.results.filter((job) => ["succeeded", "failed", "partial_failed"].includes(job.state));
    expect(terminal.length).toBeGreaterThan(0);

    const result = await call<{ dismissed_count: number }>("POST", "/jobs/dismiss-terminal", {
      idempotencyKey: "dismiss-1",
    });
    expect(result.data.dismissed_count).toBe(terminal.length);

    const after = await call<{ results: MockJob[] }>("GET", "/jobs");
    expect(after.data.results.length).toBe(before.data.results.length - terminal.length);
  });
});
