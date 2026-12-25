/**
 * 浏览器内 mock 服务：按 docs/maizhishu/contracts（openapi.yaml + jobs-and-errors.md）实现定开域路径。
 *
 * 目的不是替代后端，而是让 F1 的可见路径（主题、中英、键盘、空态、失败态、无权限）在后端未接通时可走通，
 * 并把契约里的语义固定下来：整数 ID 与版本、带引号的 If-Match、Idempotency-Key、403 PERMISSION_DENIED、
 * 404 NOT_FOUND、409 VERSION_CONFLICT / LAST_ADMIN_REQUIRED / SYSTEM_ROLE_PROTECTED / MENU_NOT_EMPTY。
 *
 * 场景通过 URL `?mzs_scenario=` 或 localStorage `mzs.mock.scenario` 切换：
 * default | empty | no_storage | error | forbidden | noaccess | annotator
 */

import { isPermissionCode, isRouteKey } from "../../access/catalog";
import type {
  AccessInfo,
  Compatibility,
  CreateProjectInput,
  Delivery,
  DeliveryCreate,
  DeliveryFormat,
  Job,
  JobActionCode,
  MenuNode,
  ModelBinding,
  ModelCheckReport,
  ModelEndpoint,
  ModelWrite,
  PrelabelPolicy,
  ProjectListParams,
  ProjectNativeFields,
  ProjectSummary,
  PurgeKind,
  PurgePreview,
  MenuNodeType,
  MzsErrorCode,
  Overview,
  Paginated,
  SystemMenuInput,
  SystemRole,
  SystemRoleInput,
  SystemUser,
  SystemUserInput,
  SystemUserListParams,
  SystemRoleListParams,
  SystemMenuListParams,
  UserPreferences,
} from "../../types";
import { MzsApiError, type MzsRequestOptions, type QueryParams } from "../client";
import { validateLabelConfig } from "../../utils/labelConfig";
import { sha256Hex } from "./sha256";
import {
  DEFAULT_LABEL_CONFIG,
  defaultPolicy,
  MOCK_ALL_PROJECTS,
  MOCK_DELIVERIES,
  MOCK_DELIVERY_FORMATS,
  MOCK_JOBS,
  MOCK_MENUS,
  MOCK_MODELS,
  MOCK_ORG_ID,
  MOCK_OVERVIEW,
  MOCK_PROJECT_NATIVE,
  MOCK_ROLES,
  MOCK_TODAY,
  MOCK_USERS,
} from "./seed";

export const MOCK_SCENARIOS = [
  "default",
  "empty",
  "no_storage",
  "error",
  "forbidden",
  "noaccess",
  "annotator",
  "manager",
  "prelabel_enabled",
] as const;

export type MockScenario = (typeof MOCK_SCENARIOS)[number];

const SCENARIO_STORAGE_KEY = "mzs.mock.scenario";
const CURRENT_MEMBER_ID = 13;

type MockProject = ProjectSummary & ProjectNativeFields;

interface PurgeTicket {
  projectId: number;
  kind: PurgeKind;
  version: number;
  expiresAt: number;
}

interface MockState {
  users: SystemUser[];
  roles: SystemRole[];
  menus: MenuNode[];
  projects: MockProject[];
  policies: Record<number, PrelabelPolicy>;
  bindings: Record<number, ModelBinding | null>;
  jobs: Job[];
  models: ModelEndpoint[];
  deliveries: Delivery[];
  /** 模型连通测试：check_id → 报告。 */
  modelChecks: Record<string, ModelCheckReport>;
  /** 当前用户已隐藏（dismiss）的 Job id。 */
  dismissedJobs: Set<string>;
  purgeTickets: Map<string, PurgeTicket>;
  /** 已删除的项目 id：命中时仍返回 404，避免占位项目死灰复燃。 */
  deletedProjects: Set<number>;
  preferences: UserPreferences;
  accessVersion: number;
  menuSeq: number;
  roleSeq: number;
  memberSeq: number;
  projectSeq: number;
  jobSeq: number;
  modelSeq: number;
  deliverySeq: number;
  checkSeq: number;
}

interface StoredResponse {
  hash: string;
  result: MockResult;
}

interface MockResult {
  status: number;
  data: unknown;
  version: number | null;
}

const now = () => `${MOCK_TODAY}T10:00:00+08:00`;

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T;

const nextVersion = (version: number | undefined): number => (version ?? 1) + 1;

type FailFn = (status: number, code: MzsErrorCode, message: string, fields?: Record<string, string[]>) => never;

const fail: FailFn = (status, code, message, fields) => {
  throw new MzsApiError({ status, code, message, fields, requestId: "mock" });
};

/** 契约要求 If-Match 为带引号的版本号；这里宽松解析，缺失视为不校验。 */
const parseIfMatch = (value: number | string | undefined): number | null => {
  if (value === undefined || value === null || value === "") return null;
  const parsed = Number.parseInt(String(value).replace(/"/g, ""), 10);
  return Number.isNaN(parsed) ? null : parsed;
};

const paginate = <T>(items: T[], params: QueryParams | undefined): Paginated<T> => {
  const page = Math.max(1, Number(params?.page ?? 1) || 1);
  const pageSize = Math.min(100, Math.max(1, Number(params?.page_size ?? 20) || 20));
  const start = (page - 1) * pageSize;
  const results = items.slice(start, start + pageSize);

  return {
    count: items.length,
    results,
    next: start + pageSize < items.length ? `?page=${page + 1}&page_size=${pageSize}` : null,
    previous: page > 1 ? `?page=${page - 1}&page_size=${pageSize}` : null,
  };
};

const matches = (haystack: (string | null | undefined)[], query: string | undefined): boolean => {
  if (!query) return true;
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  return haystack.some((value) => (value ?? "").toLowerCase().includes(needle));
};

class MockServer {
  private state: MockState = this.initialState();

  /** 种子菜单即内置菜单：契约用 409 SYSTEM_MENU_PROTECTED 保护，接口本身不暴露该标记。 */
  private readonly builtinMenuIds = new Set(MOCK_MENUS.map((node) => node.id));

  private idempotency = new Map<string, StoredResponse>();

  private scenario: MockScenario = "default";

  constructor() {
    this.scenario = readScenario();
  }

  private initialState(): MockState {
    const projects: MockProject[] = MOCK_ALL_PROJECTS.map((project) => ({
      ...clone(project),
      label_config: MOCK_PROJECT_NATIVE[project.id]?.label_config ?? DEFAULT_LABEL_CONFIG,
      sampling: MOCK_PROJECT_NATIVE[project.id]?.sampling ?? "Sequential sampling",
      started_at: project.status === "pending" ? null : project.created_at,
    }));

    const policies: Record<number, PrelabelPolicy> = {};
    for (const project of projects) policies[project.id] = defaultPolicy();

    return {
      users: clone(MOCK_USERS),
      roles: clone(MOCK_ROLES),
      menus: clone(MOCK_MENUS),
      projects,
      policies,
      bindings: {
        45: {
          model_id: 11,
          config_digest: "mock-config-digest",
          endpoint_revision: 3,
          model_version: "yolo11n-onnx (cpu)",
          label_map: { red: "车辆", green: "行人" },
        },
      },
      jobs: clone(MOCK_JOBS),
      models: clone(MOCK_MODELS),
      deliveries: clone(MOCK_DELIVERIES),
      modelChecks: {},
      dismissedJobs: new Set(),
      purgeTickets: new Map(),
      deletedProjects: new Set(),
      preferences: { theme: "light", locale: "zh-CN" },
      accessVersion: 1,
      menuSeq: 1000,
      roleSeq: 100,
      memberSeq: 100,
      projectSeq: 46,
      jobSeq: 100,
      modelSeq: 100,
      deliverySeq: 33,
      checkSeq: 1,
    };
  }

  setScenario(scenario: MockScenario) {
    this.scenario = scenario;
    try {
      window.localStorage.setItem(SCENARIO_STORAGE_KEY, scenario);
    } catch {
      /* 隐私模式下忽略 */
    }
  }

  getScenario(): MockScenario {
    return this.scenario;
  }

  reset() {
    this.state = this.initialState();
    this.idempotency.clear();
    this.scenario = "default";
    try {
      window.localStorage.removeItem(SCENARIO_STORAGE_KEY);
    } catch {
      /* ignore */
    }
  }

  /* ---------------------------------------------------------------- 权限 */

  private currentMember(): SystemUser | undefined {
    return this.state.users.find((user) => user.member_id === CURRENT_MEMBER_ID);
  }

  private permissions(): string[] {
    if (this.scenario === "noaccess") return [];
    if (this.scenario === "annotator") {
      return this.state.roles.find((role) => role.key === "annotator")?.permission_codes ?? [];
    }
    // 任务管理员：可看模型与交付、能绑定项目，但没有接入模型的权限（契约验收口径）。
    if (this.scenario === "manager") {
      return this.state.roles.find((role) => role.key === "manager")?.permission_codes ?? [];
    }

    const member = this.currentMember();
    if (!member || !member.enabled) return [];

    const roleIds = new Set(member.role_ids);
    const codes = this.state.roles
      .filter((role) => role.enabled && roleIds.has(role.id))
      .flatMap((role) => role.permission_codes);

    return [...new Set(codes)];
  }

  /** M1 默认关闭；prelabel_enabled 场景模拟 B4 就绪后的项目。 */
  private prelabelEnabled(policy: PrelabelPolicy) {
    return policy.enabled || this.scenario === "prelabel_enabled";
  }

  private requirePermission(code: string) {
    if (this.scenario === "forbidden") fail(403, "PERMISSION_DENIED", "mock: forbidden scenario");
    if (!this.permissions().includes(code)) fail(403, "PERMISSION_DENIED", `missing permission ${code}`);
  }

  private visibleMenu(): MenuNode[] {
    if (this.scenario === "noaccess") return [];

    const granted = new Set(this.permissions());
    const enabled = this.state.menus.filter((node) => node.enabled !== false);
    const byId = new Map(enabled.map((node) => [node.id, node]));
    const visible = new Set<number>();

    const visit = (node: MenuNode): boolean => {
      const selfVisible = !node.permission || granted.has(node.permission);
      const children = enabled.filter((child) => child.parent_id === node.id);
      const childVisible = children.map(visit).some(Boolean);
      const ok = selfVisible && (node.type !== "directory" || childVisible || children.length === 0);
      if (ok) visible.add(node.id);
      return ok;
    };

    for (const node of enabled) {
      if (!node.parent_id || !byId.has(node.parent_id)) visit(node);
    }

    return enabled.filter((node) => visible.has(node.id)).sort((a, b) => a.order - b.order || a.id - b.id);
  }

  private access(): AccessInfo {
    return {
      organization_id: MOCK_ORG_ID,
      user_id: this.currentMember()?.user_id ?? 3,
      permissions: this.permissions(),
      menu_tree: this.visibleMenu(),
      access_version: this.state.accessVersion,
    };
  }

  private overview(): Overview {
    if (this.scenario === "empty") {
      return {
        project_count: 0,
        active_project_count: 0,
        task_count: 0,
        finished_task_count: 0,
        completion_rate: null,
        storage: { bytes: 0, file_count: 0, as_of: now(), coverage: "managed_only" },
        recent_projects: [],
        trend: MOCK_OVERVIEW.trend.map((point) => ({ ...point, task_count: 0 })),
        as_of: now(),
        timezone: MOCK_OVERVIEW.timezone,
      };
    }

    if (this.scenario === "no_storage") {
      return {
        ...clone(MOCK_OVERVIEW),
        storage: { bytes: null, file_count: null, as_of: null, coverage: "unavailable" },
      };
    }

    return clone(MOCK_OVERVIEW);
  }

  /* ---------------------------------------------------------------- 入口 */

  async handle<T>(
    method: string,
    path: string,
    options: MzsRequestOptions = {},
  ): Promise<{ status: number; data: T; version: string | null }> {
    // 模拟一点网络延迟，让加载态可见；单测里跳过。
    const delay = process.env.NODE_ENV === "test" ? 0 : 120;
    if (delay > 0) await new Promise((resolve) => setTimeout(resolve, delay));

    if (this.scenario === "error") fail(503, "PERSISTENCE_UNAVAILABLE", "mock: forced failure");
    if (this.scenario === "forbidden" && !path.startsWith("/me/")) {
      fail(403, "PERMISSION_DENIED", "mock: forbidden scenario");
    }

    const segments = path.split("/").filter(Boolean);
    const body = (options.body ?? {}) as Record<string, unknown>;
    const params = options.params;

    const respond = (result: MockResult) => ({
      status: result.status,
      data: result.data as T,
      version: result.version === null ? null : `"${result.version}"`,
    });

    // 幂等键：完全相同的已接受请求先重放结果，异体返回 409。
    if (options.idempotencyKey && method !== "GET") {
      const hash = JSON.stringify({ method, path, body });
      const stored = this.idempotency.get(options.idempotencyKey);
      if (stored) {
        if (stored.hash !== hash) fail(409, "IDEMPOTENCY_CONFLICT", "idempotency key reused with a different request");
        return respond(stored.result);
      }
      const result = this.route(method, segments, body, params, options);
      this.idempotency.set(options.idempotencyKey, { hash, result });
      return respond(result);
    }

    return respond(this.route(method, segments, body, params, options));
  }

  private route(
    method: string,
    segments: string[],
    body: Record<string, unknown>,
    params: QueryParams | undefined,
    options: MzsRequestOptions,
  ): MockResult {
    const [first, second] = segments;
    const rest = segments.slice(2);

    if (first === "me" && second === "access" && method === "GET") {
      return { status: 200, data: this.access(), version: null };
    }

    if (first === "me" && second === "preferences") {
      if (method === "GET") return { status: 200, data: clone(this.state.preferences), version: null };
      if (method === "PATCH") {
        const theme = body.theme;
        const locale = body.locale;
        if (theme !== undefined && !["light", "dark", "system"].includes(String(theme))) {
          fail(400, "INVALID_PARAMETER", "invalid theme", { theme: ["必须是 light / dark / system"] });
        }
        if (locale !== undefined && !["zh-CN", "en-US"].includes(String(locale))) {
          fail(400, "INVALID_PARAMETER", "invalid locale", { locale: ["必须是 zh-CN / en-US"] });
        }
        this.state.preferences = {
          theme: (theme as UserPreferences["theme"]) ?? this.state.preferences.theme,
          locale: (locale as UserPreferences["locale"]) ?? this.state.preferences.locale,
        };
        return { status: 200, data: clone(this.state.preferences), version: null };
      }
    }

    if (first === "overview" && method === "GET") {
      this.requirePermission("dashboard.view");
      return { status: 200, data: this.overview(), version: null };
    }

    // /projects 没有二级集合段：id 直接跟在 projects 后面。
    if (first === "projects") return this.projects(method, segments.slice(1), body, params, options);
    if (first === "models") return this.models(method, segments.slice(1), body, params, options);
    if (first === "deliveries") return this.deliveries(method, segments.slice(1), body, params, options);
    if (first === "jobs") return this.jobs(method, segments.slice(1), body, params, options);

    if (first === "system" && second === "users") return this.users(method, rest, body, params, options);
    if (first === "system" && second === "roles") return this.roles(method, rest, body, params, options);
    if (first === "system" && second === "menus") return this.menus(method, rest, body, params, options);

    fail(404, "NOT_FOUND", `no mock route for ${method} ${segments.join("/")}`);
  }

  /* ---------------------------------------------------------------- 项目 */

  private project(id: string | undefined): MockProject {
    const projectId = Number(id);
    const existing = this.state.projects.find((item) => item.id === projectId);
    if (existing) return existing;
    if (this.state.deletedProjects.has(projectId)) fail(404, "NOT_FOUND", "project not found");

    // 真实环境的项目 id 不一定在演示数据里：按需补一个占位项目，保证设置与预标注路径可走。
    const placeholder: MockProject = {
      id: projectId,
      title: `项目 #${projectId}`,
      description: "",
      color: null,
      creator: { id: 3, display_name: "王十九", email: "admin@mzs.local" },
      created_at: now(),
      total: 0,
      finished: 0,
      status: "pending",
      version: 1,
      label_config: DEFAULT_LABEL_CONFIG,
      sampling: "Sequential sampling",
      started_at: null,
      show_instruction: false,
      expert_instruction: "",
      show_collab_predictions: false,
    };
    this.state.projects.push(placeholder);
    this.state.policies[projectId] = defaultPolicy();
    return placeholder;
  }

  private detail(project: MockProject) {
    return {
      project: clone(project),
      model_binding: this.state.bindings[project.id] ?? null,
      prelabel_policy: clone(this.state.policies[project.id] ?? defaultPolicy()),
    };
  }

  private projects(
    method: string,
    rest: string[],
    body: Record<string, unknown>,
    params: QueryParams | undefined,
    options: MzsRequestOptions,
  ): MockResult {
    const [id, sub, action] = rest;

    if (!id) {
      if (method === "GET") {
        this.requirePermission("projects.view");
        if (this.scenario === "empty")
          return { status: 200, data: paginate([] as ProjectSummary[], params), version: null };
        const query = params as ProjectListParams | undefined;
        const filtered = this.state.projects.filter((project) => {
          if (query?.status && project.status !== query.status) return false;
          return matches([project.title, project.description], query?.q);
        });
        return { status: 200, data: paginate(filtered.map(clone), params), version: null };
      }

      if (method === "POST") {
        this.requirePermission("projects.create");
        const input = body as unknown as CreateProjectInput;
        const fields: Record<string, string[]> = {};
        const title = String(input.title ?? "").trim();
        const labelConfig = String(input.label_config ?? "").trim();
        if (!title) fields.title = ["项目名称必填"];
        // 与前端同一套结构校验：非空但非法的 XML 同样拒绝，避免 mock 比真实后端宽松。
        const configError = validateLabelConfig(labelConfig);
        if (configError === "empty") fields.label_config = ["标注配置必填"];
        else if (configError === "missing-view") fields.label_config = ["标注配置必须是包含 <View>…</View> 的 XML"];
        else if (configError === "missing-control") fields.label_config = ["标注配置缺少可用的标注控件"];

        const prelabel = input.prelabel;
        if (prelabel?.enabled) {
          // M1 未接真实模型：开启一律拒绝，不写伪绑定。
          fail(409, "PRELABEL_UNAVAILABLE", "prelabeling cannot be enabled before the model registry is available");
        }
        if (prelabel && prelabel.model_id !== undefined) {
          fields["prelabel.model_id"] = ["关闭预标注时不得携带绑定模型"];
        }
        if (Object.keys(fields).length) fail(400, "INVALID_PARAMETER", "invalid project", fields);

        const projectId = this.state.projectSeq++;
        const created: MockProject = {
          id: projectId,
          title,
          description: String(input.description ?? ""),
          color: input.color ?? null,
          creator: { id: 3, display_name: "王十九", email: "admin@mzs.local" },
          created_at: now(),
          total: 0,
          finished: 0,
          status: "pending",
          version: 1,
          label_config: labelConfig,
          sampling: "Sequential sampling",
          started_at: null,
        };
        this.state.projects.unshift(created);
        this.state.policies[projectId] = {
          ...defaultPolicy(),
          ...(prelabel
            ? {
                trigger: prelabel.trigger ?? "manual",
                display_threshold: prelabel.display_threshold ?? 0.35,
                auto_accept: false,
                accept_threshold: prelabel.accept_threshold ?? 0.9,
              }
            : {}),
        };
        return { status: 201, data: this.detail(created), version: created.version };
      }

      fail(400, "INVALID_PARAMETER", `method ${method} not allowed`);
    }

    // --- 子资源
    if (sub === "workbench" && action === "start" && method === "POST") {
      this.requirePermission("tasks.view");
      const project = this.project(id);
      if (!project.started_at) project.started_at = now();
      if (project.status === "pending") project.status = "in_progress";
      return { status: 200, data: { project_id: project.id, started_at: project.started_at }, version: null };
    }

    if (sub === "purge-preview" && method === "POST") {
      this.requirePermission("projects.purge");
      const project = this.project(id);
      const kind = body.kind as PurgeKind;
      if (!["tasks", "annotations", "predictions"].includes(kind)) {
        fail(400, "INVALID_PARAMETER", "invalid purge kind", { kind: ["必须是 tasks / annotations / predictions"] });
      }

      const counts: PurgePreview["counts"] =
        kind === "tasks"
          ? { tasks: project.total }
          : kind === "annotations"
            ? { annotations: project.finished }
            : { predictions: 0 };

      const token = `purge-${project.id}-${kind}-${project.version}-${this.state.jobSeq++}`;
      this.state.purgeTickets.set(token, {
        projectId: project.id,
        kind,
        version: project.version,
        expiresAt: Date.now() + 5 * 60 * 1000,
      });

      const preview: PurgePreview = {
        counts,
        confirm_token: token,
        expires_at: new Date(Date.now() + 5 * 60 * 1000).toISOString(),
      };
      return { status: 200, data: preview, version: null };
    }

    if (sub === "purges" && method === "POST") {
      this.requirePermission("projects.purge");
      const project = this.project(id);
      const expected = parseIfMatch(options.ifMatch);
      if (expected !== null && expected !== project.version) fail(409, "VERSION_CONFLICT", "stale version");

      const token = String(body.confirm_token ?? "");
      const ticket = this.state.purgeTickets.get(token);
      if (!ticket || ticket.projectId !== project.id) {
        fail(409, "PURGE_CONFIRMATION_INVALID", "confirmation token is invalid");
      }
      if (ticket.expiresAt < Date.now()) fail(409, "PURGE_CONFIRMATION_INVALID", "confirmation token expired");
      if (ticket.version !== project.version) fail(409, "VERSION_CONFLICT", "project changed since preview");
      if (String(body.project_name ?? "") !== project.title) {
        fail(409, "PURGE_CONFIRMATION_INVALID", "project name does not match", { project_name: ["项目名称不一致"] });
      }
      this.state.purgeTickets.delete(token);

      const job: Job = {
        id: `00000000-0000-4000-8000-${String(this.state.jobSeq++).padStart(12, "0")}`,
        number: `MT-${String(this.state.jobSeq).padStart(3, "0")}`,
        kind: "maintenance",
        project_id: project.id,
        title: `${project.title} · ${ticket.kind}`,
        state: "queued",
        progress: {
          total: ticket.kind === "tasks" ? project.total : ticket.kind === "annotations" ? project.finished : 0,
          processed: 0,
          succeeded: 0,
          failed: 0,
          skipped: 0,
          phase: "purge",
        },
        created_at: now(),
        updated_at: now(),
        version: 1,
        allowed_actions: [],
      };
      this.state.jobs.unshift(job);

      // 受理即在 mock 中落账：清理只动数据，不动模板与存储配置。
      if (ticket.kind === "tasks") {
        project.total = 0;
        project.finished = 0;
        project.status = "pending";
        project.started_at = null;
      } else if (ticket.kind === "annotations") {
        project.finished = 0;
        if (project.total > 0) project.status = "in_progress";
      }
      project.version = nextVersion(project.version);

      return { status: 202, data: clone(job), version: job.version };
    }

    if (sub === "prelabel-policy") {
      const project = this.project(id);
      if (method === "GET") {
        this.requirePermission("projects.view");
        const current = this.state.policies[project.id] ?? defaultPolicy();
        return {
          status: 200,
          data: clone({ ...current, enabled: this.prelabelEnabled(current) }),
          version: null,
        };
      }
      if (method === "PUT") {
        this.requirePermission("projects.change");
        this.requirePermission("prelabel.manage");
        const current = this.state.policies[project.id] ?? defaultPolicy();
        const expected = parseIfMatch(options.ifMatch);
        if (expected !== null && expected !== current.version) fail(409, "VERSION_CONFLICT", "stale version");

        const next = {
          enabled: Boolean(body.enabled),
          trigger: (body.trigger ?? current.trigger) as PrelabelPolicy["trigger"],
          display_threshold: Number(body.display_threshold ?? current.display_threshold),
          auto_accept: Boolean(body.auto_accept),
          accept_threshold: Number(body.accept_threshold ?? current.accept_threshold),
        };
        const fields: Record<string, string[]> = {};
        if (!["import_sync", "manual", "on_open"].includes(next.trigger)) fields.trigger = ["触发时机不合法"];
        if (!(next.display_threshold >= 0 && next.display_threshold <= 1)) fields.display_threshold = ["需在 0–1 之间"];
        if (!(next.accept_threshold >= 0 && next.accept_threshold <= 1)) fields.accept_threshold = ["需在 0–1 之间"];
        if (next.display_threshold > next.accept_threshold) fields.accept_threshold = ["接受阈值需不小于显示阈值"];
        if (Object.keys(fields).length) fail(400, "INVALID_PARAMETER", "invalid policy", fields);
        if (next.enabled)
          fail(409, "PRELABEL_UNAVAILABLE", "prelabeling cannot be enabled before the model registry is available");
        if (next.auto_accept) this.requirePermission("prelabel.auto_accept");

        const policy: PrelabelPolicy = { ...next, version: nextVersion(current.version) };
        this.state.policies[project.id] = policy;
        return { status: 200, data: clone(policy), version: policy.version };
      }
    }

    if (sub === "prelabels" && (action === "preview" || !action) && method === "POST") {
      this.requirePermission("prelabel.run");
      const project = this.project(id);
      const policy = this.state.policies[project.id] ?? defaultPolicy();
      const scope = String(body.scope ?? "unlabeled_without_prediction");
      const scopes = ["unlabeled_without_prediction", "selected", "unlabeled", "all"];
      const taskIds = Array.isArray(body.task_ids) ? (body.task_ids as unknown[]) : undefined;

      if (!scopes.includes(scope)) fail(400, "INVALID_PARAMETER", "invalid scope", { scope: ["范围不合法"] });
      if (scope === "selected" && (!taskIds || taskIds.length === 0)) {
        fail(400, "INVALID_PARAMETER", "selected scope requires task_ids", { task_ids: ["必须提交明确的任务 ID"] });
      }
      if (scope !== "selected" && taskIds !== undefined) {
        fail(400, "INVALID_PARAMETER", "task_ids only allowed for selected scope", {
          task_ids: ["非选中范围不得携带任务 ID"],
        });
      }

      const total = project.total;
      const unlabeled = Math.max(0, total - project.finished);
      const selected = taskIds?.length ?? 0;
      const counts = {
        total,
        unlabeled,
        unlabeled_without_prediction: unlabeled,
        selected,
        eligible: scope === "all" ? total : scope === "selected" ? selected : unlabeled,
      };
      const modelVersion = "yolo11n-demo";

      if (action === "preview") {
        return {
          status: 200,
          data: { ...counts, policy_version: policy.version, model_version: modelVersion },
          version: null,
        };
      }

      if (!this.prelabelEnabled(policy)) fail(409, "PRELABEL_DISABLED", "prelabeling is disabled for this project");
      if (body.policy_version !== undefined && Number(body.policy_version) !== policy.version) {
        fail(409, "POLICY_VERSION_CHANGED", "policy changed since preview");
      }

      const job: Job = {
        id: `00000000-0000-4000-8000-${String(this.state.jobSeq++).padStart(12, "0")}`,
        number: `PL-${String(this.state.jobSeq).padStart(3, "0")}`,
        kind: "prelabel",
        project_id: project.id,
        title: `${project.title} · ${scope}`,
        state: "queued",
        progress: { total: counts.eligible, processed: 0, succeeded: 0, failed: 0, skipped: 0, phase: "predict" },
        created_at: now(),
        updated_at: now(),
        version: 1,
        allowed_actions: ["pause", "cancel"],
      };
      this.state.jobs.unshift(job);
      return { status: 202, data: clone(job), version: job.version };
    }

    if (sub === "model-binding") {
      const project = this.project(id);
      if (method === "GET") {
        this.requirePermission("projects.view");
        this.requirePermission("models.view");
        return { status: 200, data: this.state.bindings[project.id] ?? null, version: null };
      }
      if (method === "PUT") {
        this.requirePermission("projects.change");
        this.requirePermission("models.view");
        this.requirePermission("models.bind");

        const modelId = body.model_id === null || body.model_id === undefined ? null : Number(body.model_id);
        if (modelId === null) {
          // 解绑：历史预测/标注不删，仅停止新任务。
          this.state.bindings[project.id] = null;
          for (const model of this.state.models) {
            model.bound_project_count = Object.values(this.state.bindings).filter(
              (item) => item?.model_id === model.id,
            ).length;
          }
          return { status: 200, data: null, version: null };
        }

        const model = this.state.models.find((item) => item.id === modelId);
        if (!model) fail(404, "NOT_FOUND", "model not found");
        if (!model.enabled) fail(409, "MODEL_UNAVAILABLE", "model is disabled");
        if (model.health === "unhealthy") fail(409, "MODEL_UNAVAILABLE", "model is unhealthy");
        const expected = Number(body.expected_endpoint_revision);
        if (Number.isFinite(expected) && expected !== model.version) {
          fail(409, "MODEL_REVISION_CHANGED", "endpoint revision changed; recheck compatibility");
        }
        const labelMap = (body.label_map ?? {}) as Record<string, string>;
        if (typeof labelMap !== "object" || Array.isArray(labelMap)) {
          fail(400, "INVALID_PARAMETER", "invalid label map", { label_map: ["标签映射必须是对象"] });
        }

        const binding: ModelBinding = {
          model_id: model.id,
          config_digest: "mock-config-digest",
          endpoint_revision: model.version,
          model_version: model.model_version ?? "unknown",
        };
        this.state.bindings[project.id] = binding;
        model.bound_project_count = Object.values(this.state.bindings).filter(
          (item) => item?.model_id === model.id,
        ).length;
        return { status: 200, data: clone(binding), version: null };
      }
    }

    if (sub === "delivery-formats" && method === "GET") {
      this.requirePermission("projects.view");
      this.requirePermission("deliveries.create");
      const project = this.project(id);
      return { status: 200, data: { formats: this.formatsFor(project.id) }, version: null };
    }

    // --- 单项目
    const project = this.project(id);

    if (method === "GET") {
      this.requirePermission("projects.view");
      return { status: 200, data: this.detail(project), version: project.version };
    }

    if (method === "PATCH") {
      // 前端 mock 扩展：契约里常规/标注配置/标注界面仍走原生项目 PATCH。
      this.requirePermission("projects.change");
      const expected = parseIfMatch(options.ifMatch);
      if (expected !== null && expected !== project.version) fail(409, "VERSION_CONFLICT", "stale version");

      const fields: Record<string, string[]> = {};
      if (body.title !== undefined && !String(body.title).trim()) fields.title = ["项目名称必填"];
      if (body.label_config !== undefined) {
        const configError = validateLabelConfig(String(body.label_config));
        if (configError === "empty") fields.label_config = ["标注配置必填"];
        else if (configError === "missing-view") fields.label_config = ["标注配置必须是包含 <View>…</View> 的 XML"];
        else if (configError === "missing-control") fields.label_config = ["标注配置缺少可用的标注控件"];
      }
      if (Object.keys(fields).length) fail(400, "INVALID_PARAMETER", "invalid project", fields);

      if (body.title !== undefined) project.title = String(body.title).trim();
      if (body.description !== undefined) project.description = String(body.description);
      if (body.color !== undefined) project.color = (body.color as string | null) ?? null;
      if (body.label_config !== undefined) project.label_config = String(body.label_config);
      if (body.sampling !== undefined) project.sampling = String(body.sampling);
      if (body.show_instruction !== undefined) project.show_instruction = Boolean(body.show_instruction);
      if (body.expert_instruction !== undefined) project.expert_instruction = String(body.expert_instruction);
      if (body.show_collab_predictions !== undefined)
        project.show_collab_predictions = Boolean(body.show_collab_predictions);
      project.version = nextVersion(project.version);
      return { status: 200, data: this.detail(project), version: project.version };
    }

    if (method === "DELETE") {
      // 前端 mock 扩展：契约里删除项目仍走原生接口。与后端一致：带了 project_name 就必须与当前项目名一致。
      this.requirePermission("projects.delete");
      if ("project_name" in body && body.project_name !== project.title) {
        fail(409, "PROJECT_NAME_MISMATCH", "project name does not match");
      }
      this.state.deletedProjects.add(project.id);
      this.state.projects = this.state.projects.filter((item) => item.id !== project.id);
      delete this.state.policies[project.id];
      delete this.state.bindings[project.id];
      return { status: 204, data: null, version: null };
    }

    fail(400, "INVALID_PARAMETER", `method ${method} not allowed`);
  }

  /* ---------------------------------------------------------------- 模型仓库 */

  /** 契约：端点地址仅 models.manage 可见。 */
  private visibleModel(model: ModelEndpoint): ModelEndpoint {
    const copy = clone(model);
    if (!this.permissions().includes("models.manage")) delete copy.endpoint;
    const projects = Object.entries(this.state.bindings)
      .filter(([, binding]) => binding?.model_id === model.id)
      .map(([projectId]) => this.state.projects.find((project) => project.id === Number(projectId)))
      .filter((project): project is MockProject => project !== undefined)
      .map(({ id, title }) => ({ id, title }))
      .sort((left, right) => left.title.localeCompare(right.title));
    copy.bound_project_count = projects.length;
    if (this.permissions().includes("projects.view")) copy.bound_projects = projects;
    else delete copy.bound_projects;
    return copy;
  }

  private model(id: string): ModelEndpoint {
    const model = this.state.models.find((item) => item.id === Number(id));
    if (!model) fail(404, "NOT_FOUND", "model not found");
    return model;
  }

  private models(
    method: string,
    rest: string[],
    body: Record<string, unknown>,
    params: QueryParams | undefined,
    options: MzsRequestOptions,
  ): MockResult {
    const [id, sub, action] = rest;

    if (!id) {
      if (method === "GET") {
        this.requirePermission("models.view");
        const query = params as { q?: string; adapter?: string; status?: string } | undefined;
        const canManage = this.permissions().includes("models.manage");
        const filtered = this.state.models.filter((model) => {
          if (query?.adapter && model.adapter !== query.adapter) return false;
          if (query?.status) {
            // 契约：status=disabled 优先判断 enabled=false。
            if (query.status === "disabled" ? model.enabled : model.health !== query.status) return false;
          }
          const haystack: (string | null | undefined)[] = [model.name, model.model_key];
          if (canManage) haystack.push(model.endpoint);
          return matches(haystack, query?.q);
        });
        return {
          status: 200,
          data: paginate(
            filtered.map((model) => this.visibleModel(model)),
            params,
          ),
          version: null,
        };
      }

      if (method === "POST") {
        this.requirePermission("models.manage");
        const input = body as ModelWrite;
        const fields: Record<string, string[]> = {};
        if (!String(input.name ?? "").trim()) fields.name = ["模型名称必填"];
        if (!String(input.endpoint ?? "").trim()) fields.endpoint = ["服务地址必填"];
        if (!["native_v1", "ls_ml"].includes(String(input.adapter)))
          fields.adapter = ["适配器必须是 native_v1 / ls_ml"];
        if (!String(input.model_key ?? "").trim()) fields.model_key = ["模型标识必填"];
        if (Object.keys(fields).length) fail(400, "INVALID_PARAMETER", "invalid model", fields);

        const created: ModelEndpoint = {
          id: this.state.modelSeq++,
          name: String(input.name).trim(),
          endpoint: String(input.endpoint).trim(),
          adapter: (input.adapter ?? "native_v1") as ModelEndpoint["adapter"],
          model_key: String(input.model_key).trim(),
          model_version: null,
          runtime: null,
          capabilities: { modalities: [], control_types: [], modes: [] },
          health: "unknown",
          checked_at: null,
          latency_ms: null,
          bound_project_count: 0,
          enabled: input.enabled ?? true,
          version: 1,
        };
        this.state.models.push(created);
        return { status: 201, data: clone(created), version: created.version };
      }

      fail(400, "INVALID_PARAMETER", `method ${method} not allowed`);
    }

    const model = this.model(id);

    if (sub === "checks") {
      if (!action && method === "POST") {
        this.requirePermission("models.manage");
        const checkId = `00000000-0000-4000-8000-${String(this.state.checkSeq++).padStart(12, "0")}`;
        this.state.modelChecks[checkId] = {
          check_id: checkId,
          status: "queued",
          endpoint_revision: model.version,
          message: "",
        };
        return { status: 202, data: { check_id: checkId }, version: null };
      }

      if (action && method === "GET") {
        this.requirePermission("models.manage");
        const report = this.state.modelChecks[action];
        if (!report) fail(404, "NOT_FOUND", "check not found");
        // mock：连通测试读一次即返回结果。
        if (report.status === "queued" || report.status === "running") {
          report.status = "succeeded";
          report.message = "mock: endpoint reachable";
          model.health = "healthy";
          model.checked_at = now();
          model.latency_ms = model.latency_ms ?? 42;
          model.version = nextVersion(model.version);
        }
        return { status: 200, data: clone(report), version: null };
      }
    }

    if (sub === "compatibility" && method === "POST") {
      this.requirePermission("models.view");
      this.requirePermission("projects.view");
      const projectId = body.project_id === undefined ? undefined : Number(body.project_id);
      const labelConfig =
        typeof body.label_config === "string" && body.label_config.trim()
          ? body.label_config
          : projectId === undefined
            ? undefined
            : (this.state.projects.find((project) => project.id === projectId)?.label_config ?? "");

      if (!labelConfig) fail(400, "INVALID_PARAMETER", "project_id or label_config is required");

      const controls = Array.from(
        labelConfig.matchAll(/<(RectangleLabels|PolygonLabels|Choices|TextArea|BoundingBoxLabels)\b/g),
      ).map((match) => match[1]);
      const labels = Array.from(labelConfig.matchAll(/<Label value="([^"]+)"/g)).map((match) => match[1]);
      const supported = model.capabilities.control_types.filter((type) => controls.includes(type));
      const issues: Compatibility["issues"] = [];
      if (controls.length === 0) {
        issues.push({ code: "NO_CONTROL", message: "标注配置未解析出控件类型" });
      } else if (supported.length === 0) {
        issues.push({
          code: "INCOMPATIBLE_CONTROL",
          message: `模型不支持项目控件：${controls.join("、")}`,
        });
      }

      const proposedLabelMap: Record<string, string> = {};
      for (const label of labels) proposedLabelMap[label] = label;

      const compatibility: Compatibility = {
        compatible: issues.length === 0,
        capabilities: clone(model.capabilities),
        issues,
        config_revision: "mock-config-revision",
        endpoint_revision: model.version,
        model_version: model.model_version,
        proposed_label_map: proposedLabelMap,
      };
      return { status: 200, data: compatibility, version: null };
    }

    if (method === "GET") {
      this.requirePermission("models.view");
      return { status: 200, data: this.visibleModel(model), version: model.version };
    }

    if (method === "PATCH") {
      this.requirePermission("models.manage");
      const expected = parseIfMatch(options.ifMatch);
      if (expected !== null && expected !== model.version) fail(409, "VERSION_CONFLICT", "stale version");

      const fields: Record<string, string[]> = {};
      if (body.name !== undefined && !String(body.name).trim()) fields.name = ["模型名称必填"];
      if (body.endpoint !== undefined && !String(body.endpoint).trim()) fields.endpoint = ["服务地址必填"];
      if (body.adapter !== undefined && !["native_v1", "ls_ml"].includes(String(body.adapter))) {
        fields.adapter = ["适配器必须是 native_v1 / ls_ml"];
      }
      if (Object.keys(fields).length) fail(400, "INVALID_PARAMETER", "invalid model", fields);

      if (body.name !== undefined) model.name = String(body.name).trim();
      if (body.endpoint !== undefined) model.endpoint = String(body.endpoint).trim();
      if (body.adapter !== undefined) model.adapter = body.adapter as ModelEndpoint["adapter"];
      if (body.model_key !== undefined) model.model_key = String(body.model_key);
      if (body.enabled !== undefined) {
        model.enabled = Boolean(body.enabled);
        // 停用后不再产生新任务，但保留历史与健康记录。
        if (!model.enabled) model.health = model.health === "unknown" ? "unknown" : model.health;
      }
      model.version = nextVersion(model.version);
      return { status: 200, data: this.visibleModel(model), version: model.version };
    }

    if (method === "DELETE") {
      this.requirePermission("models.manage");
      const expected = parseIfMatch(options.ifMatch);
      if (expected !== null && expected !== model.version) fail(409, "VERSION_CONFLICT", "stale version");
      // 契约：已绑定不可删（MODEL_BOUND），可先禁用。
      if (model.bound_project_count > 0) {
        fail(409, "MODEL_BOUND", "model is bound to projects; unbind or disable it first");
      }
      this.state.models = this.state.models.filter((item) => item.id !== model.id);
      return { status: 204, data: null, version: null };
    }

    fail(400, "INVALID_PARAMETER", `method ${method} not allowed`);
  }

  /* ---------------------------------------------------------------- 数据集交付 */

  /** 项目可用的导出格式（真实环境来自原生转换能力探测）。 */
  private formatsFor(projectId: number): DeliveryFormat[] {
    const known = MOCK_DELIVERY_FORMATS[projectId];
    if (known) return clone(known);
    const project = this.state.projects.find((item) => item.id === projectId);
    const hasImage = (project?.label_config ?? "").includes("Image");
    const hasAudio = (project?.label_config ?? "").includes("Audio");
    return [
      { key: "JSON", includes_media: false, enabled: true },
      { key: "CSV", includes_media: false, enabled: true },
      ...(hasImage ? [{ key: "YOLO", includes_media: false, enabled: true }] : []),
      ...(hasAudio ? [{ key: "ASR_MANIFEST", includes_media: true, enabled: true }] : []),
    ];
  }

  private deliveryFileMeta(
    delivery: Delivery,
    kind: "package" | "manifest",
  ): {
    filename: string;
    size_bytes: number;
    checksum: { algorithm: "sha256"; value: string };
    download_path: string;
  } {
    const filename = kind === "package" ? `${delivery.name}.zip` : `${delivery.number}-manifest.json`;
    const content = kind === "package" ? this.packageBytes(delivery) : this.manifestBytes(delivery);
    return {
      filename,
      size_bytes: content.byteLength,
      checksum: { algorithm: "sha256", value: sha256Hex(content) },
      download_path: `/api/mzs/v1/deliveries/${delivery.id}/files/${kind}`,
    };
  }

  private packageBytes(delivery: Delivery): Uint8Array {
    const text = JSON.stringify({
      delivery_id: delivery.id,
      project_id: delivery.project_id,
      format: delivery.format,
      task_count: delivery.task_count,
      annotations: [],
    });
    return new TextEncoder().encode(text);
  }

  private manifestBytes(delivery: Delivery): Uint8Array {
    const packageMeta = this.deliveryFileMeta(delivery, "package");
    const manifest = {
      schema_version: 1,
      delivery_id: delivery.id,
      project_id: delivery.project_id,
      format: delivery.format,
      captured_at: delivery.captured_at ?? delivery.created_at,
      config_digest: "mock-config-digest",
      task_count: delivery.task_count,
      package: {
        filename: packageMeta.filename,
        size_bytes: packageMeta.size_bytes,
        sha256: packageMeta.checksum.value,
      },
      files: [],
    };
    return new TextEncoder().encode(`${JSON.stringify(manifest, null, 2)}\n`);
  }

  /** 交付详情带产物元数据；下载文件每次重新鉴权。 */
  private visibleDelivery(delivery: Delivery): Delivery {
    const copy = clone(delivery);
    if (copy.status === "succeeded" && copy.snapshot_status === "available") {
      copy.package = this.deliveryFileMeta(copy, "package");
      copy.manifest = this.deliveryFileMeta(copy, "manifest");
    }
    return copy;
  }

  private deliveries(
    method: string,
    rest: string[],
    body: Record<string, unknown>,
    params: QueryParams | undefined,
    options: MzsRequestOptions,
  ): MockResult {
    const [id, sub, kind] = rest;

    if (!id) {
      if (method === "GET") {
        this.requirePermission("deliveries.view");
        const query = params as { q?: string; project_id?: number; format?: string; status?: string } | undefined;
        const filtered = this.state.deliveries.filter((delivery) => {
          if (query?.project_id !== undefined && delivery.project_id !== Number(query.project_id)) return false;
          if (query?.format && delivery.format !== query.format) return false;
          if (query?.status && delivery.status !== query.status) return false;
          return matches([delivery.number, delivery.name], query?.q);
        });
        return {
          status: 200,
          data: paginate(
            filtered.map((delivery) => this.visibleDelivery(delivery)),
            params,
          ),
          version: null,
        };
      }

      if (method === "POST") {
        this.requirePermission("projects.view");
        this.requirePermission("deliveries.create");
        const input = body as unknown as DeliveryCreate;
        const fields: Record<string, string[]> = {};
        const projectId = Number(input.project_id);
        if (!projectId) fields.project_id = ["请选择所属项目"];
        if (!String(input.name ?? "").trim()) fields.name = ["交付名称必填"];
        if (!String(input.format ?? "").trim()) fields.format = ["请选择导出格式"];
        const scopeType = input.scope?.type;
        if (scopeType !== "all" && scopeType !== "selected") fields["scope.type"] = ["范围必须是 all 或 selected"];
        if (scopeType === "selected" && !input.scope?.task_ids?.length) {
          fields["scope.task_ids"] = ["选中范围必须提交明确的任务 ID"];
        }
        if (Object.keys(fields).length) fail(400, "INVALID_PARAMETER", "invalid delivery", fields);

        const project = this.state.projects.find((item) => item.id === projectId);
        if (!project) fail(404, "NOT_FOUND", "project not found");

        const formats = this.formatsFor(projectId);
        const format = formats.find((item) => item.key === input.format);
        if (!format) fail(422, "UNSUPPORTED_FORMAT", "format is not available for this project");
        if (!format.enabled) fail(422, "UNSUPPORTED_FORMAT", format.reason ?? "format is disabled for this project");

        // include_media 省略时用格式默认（ASR_MANIFEST 默认含音频）。
        const includeMedia = input.include_media === undefined ? format.includes_media : Boolean(input.include_media);
        if (includeMedia && !format.includes_media) {
          fail(422, "UNSUPPORTED_FORMAT", "this format does not support media files");
        }

        const number = `DL-${String(this.state.deliverySeq++).padStart(3, "0")}`;
        const deliveryId = `00000000-0000-4000-8000-${String(Number(number.replace("DL-", ""))).padStart(12, "0")}`;
        const jobId = `00000000-0000-4000-8000-${String(Number(number.replace("DL-", ""))).padStart(12, "0")}`;

        const delivery: Delivery = {
          id: deliveryId,
          number,
          name: String(input.name).trim(),
          project_id: projectId,
          format: input.format,
          task_count: project.finished,
          status: "queued",
          snapshot_status: "not_captured",
          job_id: jobId,
          created_at: now(),
        };

        const job: Job = {
          id: jobId,
          number,
          kind: "delivery",
          project_id: projectId,
          title: delivery.name,
          state: "queued",
          snapshot_status: "not_captured",
          progress: { total: project.finished, processed: 0, succeeded: 0, failed: 0, skipped: 0, phase: "snapshot" },
          created_at: now(),
          updated_at: now(),
          version: 1,
          allowed_actions: ["cancel"],
          result_ref: { type: "delivery", id: deliveryId },
        };

        this.state.deliveries.unshift(delivery);
        this.state.jobs.unshift(job);
        return {
          status: 202,
          data: { delivery: this.visibleDelivery(delivery), job: clone(job) },
          version: job.version,
        };
      }

      fail(400, "INVALID_PARAMETER", `method ${method} not allowed`);
    }

    const delivery = this.state.deliveries.find((item) => item.id === id);
    if (!delivery) fail(404, "NOT_FOUND", "delivery not found");

    if (sub === "files" && kind) {
      // 文件下载走独立通道（每次重新鉴权 + 流式响应）。
      fail(404, "NOT_FOUND", "use the download channel for delivery files");
    }

    if (method === "GET") {
      this.requirePermission("deliveries.view");
      return { status: 200, data: this.visibleDelivery(delivery), version: null };
    }

    if (method === "DELETE") {
      this.requirePermission("deliveries.manage");
      const expected = parseIfMatch(options.ifMatch);
      if (expected !== null) {
        const job = this.state.jobs.find((item) => item.id === delivery.job_id);
        if (job && expected !== job.version) fail(409, "VERSION_CONFLICT", "stale version");
      }
      // 契约：只有终态可删（逻辑下架 + 独立 GC）。
      const terminal = ["succeeded", "failed", "canceled", "partial_failed"];
      if (!terminal.includes(delivery.status)) fail(409, "INVALID_JOB_STATE", "delivery is still running");
      this.state.deliveries = this.state.deliveries.filter((item) => item.id !== delivery.id);
      return { status: 204, data: null, version: null };
    }

    fail(400, "INVALID_PARAMETER", `method ${method} not allowed`);
  }

  /** 交付文件的 mock 字节：包与清单各自一份。 */
  async downloadFile(path: string): Promise<{ filename: string; bytes: Uint8Array } | null> {
    const match = /\/deliveries\/([^/]+)\/files\/(package|manifest)$/.exec(path);
    if (!match) return null;
    const delivery = this.state.deliveries.find((item) => item.id === match[1]);
    if (!delivery) return null;
    if (!this.permissions().includes("deliveries.download")) {
      fail(403, "PERMISSION_DENIED", "missing permission deliveries.download");
    }
    if (delivery.status !== "succeeded" || delivery.snapshot_status !== "available") {
      fail(404, "NOT_FOUND", "artifact is not available");
    }
    const kind = match[2] as "package" | "manifest";
    return {
      filename: this.deliveryFileMeta(delivery, kind).filename,
      bytes: kind === "package" ? this.packageBytes(delivery) : this.manifestBytes(delivery),
    };
  }

  /* ---------------------------------------------------------------- 任务中心 */

  /** 契约：维护类 Job 只在显式筛选时可见，且需要 projects.purge。 */
  private jobVisible(job: Job): boolean {
    if (job.kind === "maintenance" && !this.permissions().includes("projects.purge")) return false;
    if (!this.permissions().includes("jobs.view")) return false;
    return !this.state.dismissedJobs.has(job.id);
  }

  /** mock：读取时推进进度，便于界面看到运行中状态。 */
  private advanceJob(job: Job): Job {
    const state = job.state;
    if (state === "queued") {
      job.state = "running";
      job.progress.phase = job.kind === "delivery" ? "snapshot" : "inference";
      job.progress.processed = Math.ceil(job.progress.total / 2);
      job.progress.succeeded = job.progress.processed;
    } else if (state === "running") {
      job.state = "succeeded";
      job.progress.processed = job.progress.total;
      job.progress.succeeded = job.progress.total;
      job.progress.phase = job.kind === "delivery" ? "publish" : "inference";
      if (job.kind === "delivery") job.snapshot_status = "available";
    } else {
      return job;
    }

    job.allowed_actions = this.allowedActions(job);
    job.updated_at = now();
    this.syncDeliveryStatus(job);
    return job;
  }

  private syncDeliveryStatus(job: Job) {
    if (job.kind !== "delivery") return;
    const delivery = this.state.deliveries.find((item) => item.id === job.result_ref?.id);
    if (!delivery) return;
    delivery.status = job.state;
    if (job.snapshot_status) delivery.snapshot_status = job.snapshot_status;
    if (job.state === "succeeded" && !delivery.captured_at) delivery.captured_at = job.updated_at;
  }

  private allowedActions(job: Job): JobActionCode[] {
    // 快照过期的交付不可重试，只能移除后新建（契约 §6.4）。
    if (job.kind === "delivery" && job.snapshot_status === "expired") return ["dismiss"];
    switch (job.state) {
      case "queued":
        return job.kind === "prelabel" ? ["pause", "cancel"] : ["cancel"];
      case "running":
        return job.kind === "prelabel" ? ["pause", "cancel"] : ["cancel"];
      case "pausing":
        return ["cancel"];
      case "paused":
        return job.kind === "prelabel" ? ["resume", "cancel"] : ["cancel"];
      case "canceling":
        return [];
      case "succeeded":
        return ["dismiss"];
      case "partial_failed":
      case "failed":
        return ["retry", "dismiss"];
      case "canceled":
        return ["retry", "dismiss"];
      default:
        return [];
    }
  }

  private jobDomainPermission(kind: Job["kind"]): string {
    if (kind === "prelabel") return "prelabel.run";
    if (kind === "delivery") return "deliveries.manage";
    return "projects.purge";
  }

  private visibleJob(job: Job): Job {
    const data = clone(job);
    if (!this.permissions().includes(this.jobDomainPermission(job.kind))) {
      data.allowed_actions = data.allowed_actions.filter((action) => action === "dismiss");
    }
    return data;
  }

  private jobs(
    method: string,
    rest: string[],
    body: Record<string, unknown>,
    params: QueryParams | undefined,
    options: MzsRequestOptions,
  ): MockResult {
    const [id, sub] = rest;

    if (!id) {
      if (method === "GET") {
        this.requirePermission("jobs.view");
        const query = params as
          | {
              kind?: string;
              state?: string | string[];
              project_id?: number;
            }
          | undefined;
        const states = query?.state === undefined ? [] : ([] as string[]).concat(query.state as string | string[]);
        const filtered = this.state.jobs.filter((job) => {
          if (!this.jobVisible(job)) return false;
          // 契约：列表默认只返回预标注与交付；维护类需要显式 kind=maintenance 且有清理权限。
          if (job.kind === "maintenance" && query?.kind !== "maintenance") return false;
          if (query?.kind && job.kind !== query.kind) return false;
          if (states.length && !states.includes(job.state)) return false;
          if (query?.project_id !== undefined && job.project_id !== Number(query.project_id)) return false;
          return true;
        });
        for (const job of filtered) this.advanceJob(job);
        return {
          status: 200,
          data: paginate(
            filtered.map((job) => this.visibleJob(job)),
            params,
          ),
          version: null,
        };
      }

      fail(400, "INVALID_PARAMETER", `method ${method} not allowed`);
    }

    if (id === "dismiss-terminal" && method === "POST") {
      this.requirePermission("jobs.view");
      let dismissed = 0;
      for (const job of this.state.jobs) {
        if (!this.jobVisible(job)) continue;
        if (!["succeeded", "failed", "partial_failed", "canceled"].includes(job.state)) continue;
        this.state.dismissedJobs.add(job.id);
        dismissed += 1;
      }
      return { status: 200, data: { dismissed_count: dismissed }, version: null };
    }

    const job = this.state.jobs.find((item) => item.id === id);
    if (!job) fail(404, "NOT_FOUND", "job not found");

    if (sub === "actions" && method === "POST") {
      this.requirePermission("jobs.view");
      if (!this.jobVisible(job)) fail(404, "NOT_FOUND", "job not found");
      const action = String(body.action ?? "") as JobActionCode;
      if (action !== "dismiss") this.requirePermission(this.jobDomainPermission(job.kind));
      const allowed = job.allowed_actions.length ? job.allowed_actions : this.allowedActions(job);
      if (!["pause", "resume", "cancel", "retry", "dismiss"].includes(action)) {
        fail(400, "INVALID_PARAMETER", "unknown action", { action: ["动作不合法"] });
      }
      if (!allowed.includes(action)) {
        // 快照过期的交付即便绕过界面直接重试，也按契约返回 409。
        if (action === "retry" && job.kind === "delivery" && job.snapshot_status === "expired") {
          fail(409, "SNAPSHOT_EXPIRED", "snapshot expired; create a new delivery");
        }
        fail(409, "INVALID_JOB_STATE", `action ${action} is not allowed in state ${job.state}`);
      }
      if (action === "retry" && !options.idempotencyKey) {
        fail(400, "INVALID_PARAMETER", "retry requires an Idempotency-Key header");
      }

      if (action === "retry") {
        if (job.kind === "delivery" && job.snapshot_status === "expired") {
          fail(409, "SNAPSHOT_EXPIRED", "snapshot expired; create a new delivery");
        }
        job.state = "queued";
        job.progress.processed = 0;
        job.progress.succeeded = 0;
        job.progress.failed = 0;
        job.progress.skipped = 0;
        job.progress.phase = job.kind === "delivery" ? "snapshot" : "inference";
      } else if (action === "pause") {
        job.state = job.state === "running" ? "pausing" : "paused";
      } else if (action === "resume") {
        job.state = "queued";
      } else if (action === "cancel") {
        job.state = "canceled";
      } else if (action === "dismiss") {
        this.state.dismissedJobs.add(job.id);
      }

      job.version = nextVersion(job.version);
      job.updated_at = now();
      job.allowed_actions = action === "dismiss" ? [] : this.allowedActions(job);
      this.syncDeliveryStatus(job);
      return { status: action === "retry" ? 202 : 200, data: clone(job), version: job.version };
    }

    if (method === "GET") {
      this.requirePermission("jobs.view");
      if (!this.jobVisible(job)) fail(404, "NOT_FOUND", "job not found");
      this.advanceJob(job);
      return { status: 200, data: this.visibleJob(job), version: job.version };
    }

    fail(400, "INVALID_PARAMETER", `method ${method} not allowed`);
  }

  /* ---------------------------------------------------------------- 用户 */

  private isLastAdmin(memberId: number, next: { enabled: boolean; role_ids: number[] }): boolean {
    const adminRoleIds = new Set(this.state.roles.filter((role) => role.key === "admin").map((role) => role.id));
    const isAdmin = (user: SystemUser) => user.enabled && user.role_ids.some((id) => adminRoleIds.has(id));

    const target = this.state.users.find((user) => user.member_id === memberId);
    if (!target || !isAdmin(target)) return false;

    const stillAdmin = next.enabled && next.role_ids.some((id) => adminRoleIds.has(id));
    if (stillAdmin) return false;

    return !this.state.users.some((user) => user.member_id !== memberId && isAdmin(user));
  }

  private users(
    method: string,
    rest: string[],
    body: Record<string, unknown>,
    params: QueryParams | undefined,
    options: MzsRequestOptions,
  ): MockResult {
    this.requirePermission("system.users.manage");
    const [id] = rest;

    if (!id) {
      if (method === "GET") {
        const query = params as SystemUserListParams | undefined;
        const filtered = this.state.users.filter((user) => {
          if (query?.enabled !== undefined && user.enabled !== query.enabled) return false;
          if (query?.role_id !== undefined && !user.role_ids.includes(query.role_id)) return false;
          return matches([user.email, user.display_name], query?.q);
        });
        return { status: 200, data: paginate(filtered, params), version: null };
      }

      if (method === "POST") {
        const input = body as unknown as SystemUserInput;
        const fields: Record<string, string[]> = {};
        const email = String(input.email ?? "").trim();
        if (!email) fields.email = ["邮箱必填"];
        else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) fields.email = ["邮箱格式不正确"];
        if (this.state.users.some((user) => user.email.toLowerCase() === email.toLowerCase())) {
          fail(400, "INVALID_PARAMETER", "email already a member of this organization", {
            email: ["该邮箱已是本组织成员"],
          });
        }
        const roleIds = input.role_ids ?? [];
        const unknownRoles = roleIds.filter((roleId) => !this.state.roles.some((role) => role.id === roleId));
        if (unknownRoles.length) fields.role_ids = [`未知角色：${unknownRoles.join(", ")}`];
        if (Object.keys(fields).length) fail(400, "INVALID_PARAMETER", "invalid member", fields);

        const memberId = this.state.memberSeq++;
        const created: SystemUser = {
          member_id: memberId,
          user_id: memberId,
          email,
          display_name: String(input.display_name ?? email.split("@")[0]),
          enabled: input.enabled ?? true,
          role_ids: [...roleIds],
          created_at: now(),
          version: 1,
        };
        this.state.users.push(created);
        this.bumpAccess();
        return { status: 201, data: clone(created), version: created.version ?? null };
      }

      fail(400, "INVALID_PARAMETER", `method ${method} not allowed`);
    }

    const memberId = Number(id);
    const user = this.state.users.find((item) => item.member_id === memberId);
    if (!user) fail(404, "NOT_FOUND", "member not found");

    if (method === "GET") return { status: 200, data: clone(user), version: user.version };

    if (method === "PATCH") {
      const expected = parseIfMatch(options.ifMatch);
      if (expected !== null && expected !== user.version) fail(409, "VERSION_CONFLICT", "stale version");

      // 契约：改角色分配还需要 system.roles.manage。
      if (body.role_ids !== undefined) this.requirePermission("system.roles.manage");

      const next = {
        enabled: body.enabled === undefined ? user.enabled : Boolean(body.enabled),
        role_ids: Array.isArray(body.role_ids) ? (body.role_ids as number[]) : user.role_ids,
      };
      const unknownRoles = next.role_ids.filter((roleId) => !this.state.roles.some((role) => role.id === roleId));
      if (unknownRoles.length) {
        fail(400, "INVALID_PARAMETER", "invalid roles", { role_ids: [`未知角色：${unknownRoles.join(", ")}`] });
      }
      if (this.isLastAdmin(memberId, next))
        fail(409, "LAST_ADMIN_REQUIRED", "cannot remove the last active administrator");

      user.enabled = next.enabled;
      user.role_ids = [...next.role_ids];
      if (body.display_name !== undefined) user.display_name = String(body.display_name);
      user.version = nextVersion(user.version);
      this.bumpAccess();
      return { status: 200, data: clone(user), version: user.version };
    }

    if (method === "DELETE") {
      const expected = parseIfMatch(options.ifMatch);
      if (expected !== null && expected !== user.version) fail(409, "VERSION_CONFLICT", "stale version");
      if (this.isLastAdmin(memberId, { enabled: false, role_ids: [] })) {
        fail(409, "LAST_ADMIN_REQUIRED", "cannot remove the last active administrator");
      }
      this.state.users = this.state.users.filter((item) => item.member_id !== memberId);
      this.bumpAccess();
      return { status: 204, data: null, version: null };
    }

    fail(400, "INVALID_PARAMETER", `method ${method} not allowed`);
  }

  /* ---------------------------------------------------------------- 角色 */

  private roles(
    method: string,
    rest: string[],
    body: Record<string, unknown>,
    params: QueryParams | undefined,
    options: MzsRequestOptions,
  ): MockResult {
    this.requirePermission("system.roles.manage");
    const [id, sub] = rest;

    const withCounts = (role: SystemRole): SystemRole => ({
      ...role,
      member_count: this.state.users.filter((user) => user.role_ids.includes(role.id)).length,
    });

    if (!id) {
      if (method === "GET") {
        const query = params as SystemRoleListParams | undefined;
        const filtered = this.state.roles.filter((role) => {
          if (query?.enabled !== undefined && role.enabled !== query.enabled) return false;
          return matches([role.name, role.key, role.description], query?.q);
        });
        return { status: 200, data: paginate(filtered.map(withCounts), params), version: null };
      }

      if (method === "POST") {
        const input = body as unknown as SystemRoleInput;
        const fields: Record<string, string[]> = {};
        const key = String(input.key ?? "").trim();
        const name = String(input.name ?? "").trim();
        if (!name) fields.name = ["角色名称必填"];
        if (!/^[a-z][a-z0-9_]{1,31}$/.test(key)) fields.key = ["标识需为 2–32 位小写字母、数字或下划线，且以字母开头"];
        if (this.state.roles.some((role) => role.key === key)) {
          fail(400, "INVALID_PARAMETER", "role key already exists", { key: ["标识已存在"] });
        }
        if (Object.keys(fields).length) fail(400, "INVALID_PARAMETER", "invalid role", fields);

        const roleId = this.state.roleSeq++;
        const created: SystemRole = {
          id: roleId,
          key,
          name,
          description: String(input.description ?? ""),
          enabled: input.enabled ?? true,
          permission_codes: [],
          member_count: 0,
          system: false,
          created_at: now(),
          version: 1,
        };
        this.state.roles.push(created);
        this.bumpAccess();
        return { status: 201, data: clone(created), version: created.version ?? null };
      }

      fail(400, "INVALID_PARAMETER", `method ${method} not allowed`);
    }

    const role = this.state.roles.find((item) => item.id === Number(id));
    if (!role) fail(404, "NOT_FOUND", "role not found");

    if (sub === "permissions" && method === "PUT") {
      const expected = parseIfMatch(options.ifMatch);
      if (expected !== null && expected !== role.version) fail(409, "VERSION_CONFLICT", "stale version");
      const codes = Array.isArray(body.permission_codes) ? (body.permission_codes as unknown[]) : null;
      if (!codes) {
        fail(400, "INVALID_PARAMETER", "permission_codes required", { permission_codes: ["必须提交权限码数组"] });
      }
      const invalid = codes.filter((code) => !isPermissionCode(code));
      if (invalid.length) {
        fail(400, "INVALID_PARAMETER", "unknown permission codes", {
          permission_codes: [`无效权限码：${invalid.join(", ")}`],
        });
      }

      role.permission_codes = [...new Set(codes as string[])];
      role.version = nextVersion(role.version);
      this.bumpAccess();
      return { status: 200, data: clone(withCounts(role)), version: role.version };
    }

    if (method === "GET") return { status: 200, data: clone(withCounts(role)), version: role.version };

    if (method === "PATCH") {
      const expected = parseIfMatch(options.ifMatch);
      if (expected !== null && expected !== role.version) fail(409, "VERSION_CONFLICT", "stale version");
      const nextEnabled = body.enabled === undefined ? role.enabled : Boolean(body.enabled);
      if (role.system && nextEnabled !== role.enabled) {
        fail(409, "SYSTEM_ROLE_PROTECTED", "built-in roles cannot be disabled");
      }
      if (body.key !== undefined && body.key !== role.key) {
        fail(400, "INVALID_PARAMETER", "role key is immutable", { key: ["标识创建后不可修改"] });
      }

      role.name = body.name === undefined ? role.name : String(body.name);
      role.description = body.description === undefined ? role.description : String(body.description);
      role.enabled = nextEnabled;
      role.version = nextVersion(role.version);
      this.bumpAccess();
      return { status: 200, data: clone(withCounts(role)), version: role.version };
    }

    if (method === "DELETE") {
      const expected = parseIfMatch(options.ifMatch);
      if (expected !== null && expected !== role.version) fail(409, "VERSION_CONFLICT", "stale version");
      if (role.system) fail(409, "SYSTEM_ROLE_PROTECTED", "built-in roles cannot be deleted");
      if (this.state.users.some((user) => user.role_ids.includes(role.id))) {
        fail(409, "ROLE_HAS_MEMBERS", "role still assigned to members");
      }
      this.state.roles = this.state.roles.filter((item) => item.id !== role.id);
      this.bumpAccess();
      return { status: 204, data: null, version: null };
    }

    fail(400, "INVALID_PARAMETER", `method ${method} not allowed`);
  }

  /* ---------------------------------------------------------------- 菜单 */

  private menus(
    method: string,
    rest: string[],
    body: Record<string, unknown>,
    params: QueryParams | undefined,
    options: MzsRequestOptions,
  ): MockResult {
    this.requirePermission("system.menus.manage");
    const [id] = rest;

    const validate = (input: SystemMenuInput, selfId?: number) => {
      const fields: Record<string, string[]> = {};
      const types: MenuNodeType[] = ["directory", "page", "button"];

      // system 是只读字段：写入时携带即拒绝。
      if ("system" in input) fields.system = ["内置标记为只读字段，不可提交"];

      if (!types.includes(input.type)) fields.type = ["类型必须是 directory / page / button"];
      if (!String(input.key ?? "").trim()) fields.key = ["标识必填"];
      if (!String(input.title_zh ?? "").trim()) fields.title_zh = ["中文名称必填"];
      if (!String(input.title_en ?? "").trim()) fields.title_en = ["英文名称必填"];

      if (this.state.menus.some((node) => node.key === input.key && node.id !== selfId)) {
        fail(400, "INVALID_PARAMETER", "menu key already exists", { key: ["标识已存在"] });
      }

      if (input.type === "page") {
        if (!input.route_key) fields.route_key = ["页面必须选择站内路由"];
        else if (!isRouteKey(input.route_key)) fields.route_key = ["路由不在白名单内"];
      } else if (input.route_key) {
        fields.route_key = ["只有页面类型可以绑定路由"];
      }

      if (input.permission && !isPermissionCode(input.permission)) {
        fields.permission = ["权限码不在白名单内"];
      }

      if (input.parent_id !== null && input.parent_id !== undefined) {
        const parent = this.state.menus.find((node) => node.id === input.parent_id);
        if (!parent) fields.parent_id = ["上级不存在"];
        else if (selfId !== undefined) {
          // 成环检查：上级链上不能出现自己。
          let cursor: MenuNode | undefined = parent;
          while (cursor) {
            if (cursor.id === selfId) {
              fail(400, "INVALID_PARAMETER", "menu parent would create a cycle", { parent_id: ["上级选择会形成循环"] });
            }
            cursor = cursor.parent_id ? this.state.menus.find((node) => node.id === cursor?.parent_id) : undefined;
          }
        }
      }

      if (Object.keys(fields).length) fail(400, "INVALID_PARAMETER", "invalid menu", fields);
    };

    if (!id) {
      if (method === "GET") {
        const query = params as SystemMenuListParams | undefined;
        const filtered = this.state.menus.filter((node) => {
          if (query?.type && node.type !== query.type) return false;
          return matches([node.title_zh, node.title_en, node.route_key, node.permission, node.key], query?.q);
        });
        return { status: 200, data: paginate(this.sortTree(filtered), params), version: null };
      }

      if (method === "POST") {
        const input = body as unknown as SystemMenuInput;
        validate(input);
        const created: MenuNode = {
          id: this.state.menuSeq++,
          type: input.type,
          key: String(input.key).trim(),
          parent_id: input.parent_id ?? null,
          title_zh: String(input.title_zh).trim(),
          title_en: String(input.title_en).trim(),
          route_key: input.route_key ?? null,
          permission: input.permission ?? null,
          order: Number(input.order ?? 0),
          enabled: input.enabled ?? true,
          version: 1,
          system: false,
        };
        this.state.menus.push(created);
        this.bumpAccess();
        return { status: 201, data: clone(created), version: created.version ?? null };
      }

      fail(400, "INVALID_PARAMETER", `method ${method} not allowed`);
    }

    const node = this.state.menus.find((item) => item.id === Number(id));
    if (!node) fail(404, "NOT_FOUND", "menu not found");

    if (method === "PATCH") {
      const expected = parseIfMatch(options.ifMatch);
      if (expected !== null && expected !== node.version) fail(409, "VERSION_CONFLICT", "stale version");
      const merged: SystemMenuInput = {
        type: (body.type as MenuNodeType) ?? node.type,
        key: (body.key as string) ?? node.key,
        parent_id: body.parent_id === undefined ? node.parent_id : (body.parent_id as number | null),
        title_zh: (body.title_zh as string) ?? node.title_zh,
        title_en: (body.title_en as string) ?? node.title_en,
        route_key: body.route_key === undefined ? node.route_key : (body.route_key as string | null),
        permission: body.permission === undefined ? node.permission : (body.permission as string | null),
        order: body.order === undefined ? node.order : Number(body.order),
        enabled: body.enabled === undefined ? node.enabled : Boolean(body.enabled),
      };

      validate(merged, node.id);
      if (this.builtinMenuIds.has(node.id) && merged.enabled === false) {
        fail(409, "SYSTEM_MENU_PROTECTED", "built-in menus cannot be disabled");
      }

      Object.assign(node, merged, { version: nextVersion(node.version) });
      this.bumpAccess();
      return { status: 200, data: clone(node), version: node.version ?? null };
    }

    if (method === "DELETE") {
      const expected = parseIfMatch(options.ifMatch);
      if (expected !== null && expected !== node.version) fail(409, "VERSION_CONFLICT", "stale version");
      if (this.builtinMenuIds.has(node.id)) fail(409, "SYSTEM_MENU_PROTECTED", "built-in menus cannot be deleted");
      if (this.state.menus.some((child) => child.parent_id === node.id))
        fail(409, "MENU_NOT_EMPTY", "menu has children");
      this.state.menus = this.state.menus.filter((item) => item.id !== node.id);
      this.bumpAccess();
      return { status: 204, data: null, version: null };
    }

    fail(400, "INVALID_PARAMETER", `method ${method} not allowed`);
  }

  /** 菜单列表按树的前序返回，父级在前，同级按 order。 */
  private sortTree(nodes: MenuNode[]): MenuNode[] {
    const ids = new Set(nodes.map((node) => node.id));
    const byParent = new Map<number | null, MenuNode[]>();

    for (const node of nodes) {
      const parentId = node.parent_id !== null && ids.has(node.parent_id) ? node.parent_id : null;
      const list = byParent.get(parentId) ?? [];
      list.push(node);
      byParent.set(parentId, list);
    }

    const result: MenuNode[] = [];
    const walk = (parentId: number | null) => {
      const children = (byParent.get(parentId) ?? []).sort((a, b) => a.order - b.order || a.id - b.id);
      for (const child of children) {
        result.push(child);
        walk(child.id);
      }
    };
    walk(null);

    return result;
  }

  private bumpAccess() {
    this.state.accessVersion += 1;
  }
}

const isScenario = (value: string | null | undefined): value is MockScenario =>
  !!value && (MOCK_SCENARIOS as readonly string[]).includes(value);

function readScenario(): MockScenario {
  try {
    const fromQuery = new URLSearchParams(window.location.search).get("mzs_scenario");
    if (isScenario(fromQuery)) return fromQuery;
    const stored = window.localStorage.getItem(SCENARIO_STORAGE_KEY);
    if (isScenario(stored)) return stored;
  } catch {
    /* ignore */
  }
  return "default";
}

export const mockServer = new MockServer();
