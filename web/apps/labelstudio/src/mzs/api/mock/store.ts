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
  CreateProjectInput,
  Job,
  MenuNode,
  ModelBinding,
  ModelSummary,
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
import {
  DEFAULT_LABEL_CONFIG,
  defaultPolicy,
  MOCK_ALL_PROJECTS,
  MOCK_MENUS,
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
      bindings: {},
      jobs: [],
      purgeTickets: new Map(),
      deletedProjects: new Set(),
      preferences: { theme: "light", locale: "zh-CN" },
      accessVersion: 1,
      menuSeq: 1000,
      roleSeq: 100,
      memberSeq: 100,
      projectSeq: 46,
      jobSeq: 1,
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
    if (first === "models" && method === "GET") {
      this.requirePermission("models.view");
      // M1 未接入模型仓库：列表为空。
      return { status: 200, data: paginate([] as ModelSummary[], params), version: null };
    }
    if (first === "jobs" && method === "GET" && second) return this.job(second);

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

    if (sub === "model-binding" && method === "GET") {
      this.requirePermission("projects.view");
      const project = this.project(id);
      return { status: 200, data: this.state.bindings[project.id] ?? null, version: null };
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

  private job(id: string): MockResult {
    this.requirePermission("jobs.view");
    const job = this.state.jobs.find((item) => item.id === id);
    if (!job) fail(404, "NOT_FOUND", "job not found");

    // mock 里按读取推进状态：queued → running → succeeded，便于界面看到进度。
    if (job.state === "queued") {
      job.state = "running";
      job.progress.processed = Math.ceil(job.progress.total / 2);
      job.progress.succeeded = job.progress.processed;
    } else if (job.state === "running") {
      job.state = "succeeded";
      job.progress.processed = job.progress.total;
      job.progress.succeeded = job.progress.total;
    }
    job.updated_at = now();

    return { status: 200, data: clone(job), version: job.version };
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
        fail(400, "INVALID_PARAMETER", "role still assigned to members", { id: ["请先解除成员的角色分配"] });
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
