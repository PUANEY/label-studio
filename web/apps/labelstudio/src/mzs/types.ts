/**
 * 迈智数定开域（/api/mzs/v1）前端契约类型。
 *
 * 与 docs/maizhishu/contracts/openapi.yaml（v0.1.0）对齐：JSON 使用 snake_case；
 * LS 既有 ID 与定开资源 ID 均为整数；资源版本 `version` 为整数，写操作通过带引号的 `If-Match` 提交；
 * 错误码取自 docs/maizhishu/contracts/jobs-and-errors.md，前端按 code 本地化。
 */

export type Locale = "zh-CN" | "en-US";
export type ThemePreference = "light" | "dark" | "system";

/** 稳定错误码（jobs-and-errors.md）。未知 code 回退到通用提示并保留 request_id。 */
export type MzsErrorCode =
  | "INVALID_PARAMETER"
  | "AUTHENTICATION_REQUIRED"
  | "PERMISSION_DENIED"
  | "NOT_FOUND"
  | "VERSION_CONFLICT"
  | "IDEMPOTENCY_CONFLICT"
  | "INVALID_JOB_STATE"
  | "LAST_ADMIN_REQUIRED"
  | "SYSTEM_ROLE_PROTECTED"
  | "ROLE_HAS_MEMBERS"
  | "MENU_NOT_EMPTY"
  | "SYSTEM_MENU_PROTECTED"
  | "INCOMPATIBLE_CONFIG"
  | "UNSUPPORTED_FORMAT"
  | "INELIGIBLE_TASKS"
  | "RATE_LIMITED"
  | "PERSISTENCE_UNAVAILABLE"
  | (string & {});

export interface MzsErrorBody {
  error: {
    code: MzsErrorCode;
    message: string;
    fields?: Record<string, string[]>;
    request_id?: string;
  };
}

export interface Paginated<T> {
  count: number;
  results: T[];
  next: string | null;
  previous: string | null;
}

/* ------------------------------------------------------------------ 访问与偏好 */

export type MenuNodeType = "directory" | "page" | "button";

export interface MenuNode {
  id: number;
  type: MenuNodeType;
  key: string;
  parent_id: number | null;
  title_zh: string;
  title_en: string;
  route_key: string | null;
  permission: string | null;
  order: number;
  /** ManagedMenu（/system/menus）才下发；access 的 menu_tree 里可能没有。 */
  enabled?: boolean;
  version?: number;
  /** 内置菜单：不可删除、不可停用（服务端 409 SYSTEM_MENU_PROTECTED）。契约补充字段，缺失时按非内置处理。 */
  system?: boolean;
}

export interface AccessInfo {
  organization_id: number;
  user_id: number;
  permissions: string[];
  menu_tree: MenuNode[];
  access_version: number;
}

export interface UserPreferences {
  theme: ThemePreference;
  locale: Locale;
}

/* ------------------------------------------------------------------ 首页概览 */

export type ProjectStatus = "pending" | "in_progress" | "completed";

export interface ProjectCreator {
  id: number;
  display_name: string;
  email?: string;
}

export interface ProjectSummary {
  id: number;
  title: string;
  description: string;
  color: string | null;
  creator: ProjectCreator | null;
  created_at: string;
  total: number;
  finished: number;
  status: ProjectStatus;
  version: number;
}

/** 前端 mock 扩展：真实模式下这些字段来自原生项目接口。 */
export interface ProjectNativeFields {
  label_config?: string;
  sampling?: string;
  started_at?: string | null;
  show_instruction?: boolean;
  expert_instruction?: string;
  show_collab_predictions?: boolean;
  color?: string | null;
}

export type PrelabelTrigger = "import_sync" | "manual" | "on_open";

export interface PrelabelPolicyWrite {
  enabled: boolean;
  trigger: PrelabelTrigger;
  display_threshold: number;
  auto_accept: boolean;
  accept_threshold: number;
}

export interface PrelabelPolicy extends PrelabelPolicyWrite {
  version: number;
}

export interface ModelBinding {
  model_id: number;
  config_digest: string;
  endpoint_revision: number;
  model_version: string;
  label_map?: Record<string, string>;
  requires_revalidation?: boolean;
}

export interface ProjectDetail {
  project: ProjectSummary & ProjectNativeFields;
  model_binding: ModelBinding | null;
  prelabel_policy: PrelabelPolicy;
}

export interface CreateProjectInput {
  title: string;
  description?: string;
  color?: string | null;
  label_config: string;
  prelabel?: Partial<PrelabelPolicyWrite> & {
    model_id?: number;
    label_map?: Record<string, string>;
    expected_endpoint_revision?: number;
  };
}

export interface ProjectListParams extends ListParams {
  status?: ProjectStatus;
}

export type PurgeKind = "tasks" | "annotations" | "predictions";

export interface PurgePreview {
  counts: Partial<Record<PurgeKind, number>>;
  confirm_token: string;
  expires_at: string;
}

export type JobKind = "prelabel" | "delivery" | "maintenance";
export type JobState =
  | "queued"
  | "running"
  | "pausing"
  | "paused"
  | "canceling"
  | "canceled"
  | "succeeded"
  | "partial_failed"
  | "failed";
export type JobActionCode = "pause" | "resume" | "cancel" | "retry" | "dismiss";

export interface Job {
  id: string;
  number: string;
  kind: JobKind;
  project_id: number | null;
  title: string;
  state: JobState;
  progress: { total: number; processed: number; succeeded: number; failed: number; skipped: number; phase: string };
  created_at: string;
  updated_at: string;
  version: number;
  allowed_actions: JobActionCode[];
  failure_reasons?: Array<{ code: string; count: number }>;
  result_ref?: { type: "project" | "task" | "delivery"; id: number | string };
  error_code?: string;
  /** 仅交付类任务下发（openapi.yaml Job.snapshot_status）。 */
  snapshot_status?: SnapshotStatus;
}

/* ------------------------------------------------------------------ 模型仓库 */

export type ModelAdapter = "native_v1" | "ls_ml";
export type ModelHealth = "unknown" | "healthy" | "unhealthy" | "stale";
export type ModelStatus = ModelHealth | "disabled";

export interface ModelCapabilities {
  modalities: string[];
  control_types: string[];
  modes: ("batch" | "interactive")[];
}

export interface ModelRuntime {
  provider: string;
  device: string;
  arch: string;
}

export interface ModelEndpoint {
  id: number;
  name: string;
  /** 仅 models.manage 可见（服务端不下发时按未授权处理）。 */
  endpoint?: string;
  adapter: ModelAdapter;
  model_key: string;
  model_version: string | null;
  runtime: ModelRuntime | null;
  capabilities: ModelCapabilities;
  health: ModelHealth;
  checked_at: string | null;
  latency_ms: number | null;
  bound_project_count: number;
  /** Included in model lists only for users who can view projects. */
  bound_projects?: Array<Pick<ProjectSummary, "id" | "title">>;
  enabled: boolean;
  version: number;
}

export interface ModelWrite {
  name?: string;
  endpoint?: string;
  adapter?: ModelAdapter;
  model_key?: string;
  /** 凭证引用只写不回显。 */
  credential_ref?: string | null;
  enabled?: boolean;
}

export interface ModelCheckAccepted {
  check_id: string;
}

export interface ModelCheckReport extends ModelCheckAccepted {
  status: "queued" | "running" | "succeeded" | "failed";
  endpoint_revision: number;
  message?: string;
}

export interface CompatibilityIssue {
  code: string;
  message: string;
}

export interface Compatibility {
  compatible: boolean;
  capabilities: ModelCapabilities;
  issues: CompatibilityIssue[];
  config_revision: string;
  endpoint_revision: number;
  model_version: string | null;
  proposed_label_map: Record<string, string>;
}

export interface ModelListParams extends ListParams {
  adapter?: ModelAdapter;
  status?: ModelStatus;
}

/* ------------------------------------------------------------------ 数据集交付 */

export type SnapshotStatus = "not_captured" | "available" | "expired";
export type FileKind = "package" | "manifest";

export interface DeliveryFormat {
  key: string;
  includes_media: boolean;
  enabled: boolean;
  reason?: string;
}

export interface DeliveryFormats {
  formats: DeliveryFormat[];
}

export interface FileMetadata {
  size_bytes: number;
  checksum: { algorithm: "sha256"; value: string };
  filename: string;
  download_path: string;
}

export interface Delivery {
  id: string;
  number: string;
  name: string;
  project_id: number;
  format: string;
  task_count: number;
  status: JobState;
  snapshot_status: SnapshotStatus;
  captured_at?: string;
  package?: FileMetadata;
  manifest?: FileMetadata;
  job_id: string;
  created_at: string;
}

export interface DeliveryAccepted {
  delivery: Delivery;
  job: Job;
}

export interface DeliveryCreate {
  project_id: number;
  name: string;
  format: string;
  scope: { type: "all" | "selected"; task_ids?: number[] };
  /** 省略时用格式默认（ASR_MANIFEST 默认含音频）。 */
  include_media?: boolean;
}

export interface DeliveryListParams extends ListParams {
  project_id?: number;
  format?: string;
  status?: JobState;
}

export interface JobListParams extends ListParams {
  kind?: JobKind;
  state?: JobState[];
  project_id?: number;
}

export interface ModelSummary {
  id: number;
  name: string;
  adapter: "native_v1" | "ls_ml";
  model_key: string;
  model_version: string | null;
  enabled: boolean;
  health: "unknown" | "healthy" | "unhealthy" | "stale";
  bound_project_count: number;
  version: number;
}

export type StorageCoverage = "managed_only" | "partial" | "unavailable";

export interface OverviewStorage {
  /** 未知时为 null，不得当作 0。 */
  bytes: number | null;
  file_count: number | null;
  as_of: string | null;
  coverage: StorageCoverage;
}

export interface TrendPoint {
  date: string;
  task_count: number;
}

export interface Overview {
  project_count: number;
  active_project_count: number;
  task_count: number;
  finished_task_count: number;
  /** 空数据时为 null。 */
  completion_rate: number | null;
  storage: OverviewStorage;
  recent_projects: ProjectSummary[];
  /** 14 个含零自然日。 */
  trend: TrendPoint[];
  as_of: string;
  timezone: string;
}

/* ------------------------------------------------------------------ 系统管理 */

export interface SystemUser {
  member_id: number;
  email: string;
  display_name: string;
  enabled: boolean;
  role_ids: number[];
  version: number;
  /** 契约未强制；后端未下发时界面显示占位。 */
  user_id?: number;
  created_at?: string;
}

export interface SystemUserInput {
  email?: string;
  display_name?: string;
  enabled?: boolean;
  role_ids?: number[];
}

export interface SystemRole {
  id: number;
  key: string;
  name: string;
  description: string;
  enabled: boolean;
  permission_codes: string[];
  member_count: number;
  system: boolean;
  version: number;
  /** 契约未强制。 */
  created_at?: string;
}

export interface SystemRoleInput {
  key?: string;
  name?: string;
  description?: string;
  enabled?: boolean;
}

export interface SystemMenuInput {
  type: MenuNodeType;
  key: string;
  parent_id: number | null;
  title_zh: string;
  title_en: string;
  route_key: string | null;
  permission: string | null;
  order: number;
  enabled?: boolean;
}

export interface ListParams {
  q?: string;
  page?: number;
  page_size?: number;
}

export interface SystemUserListParams extends ListParams {
  enabled?: boolean;
  role_id?: number;
}

export interface SystemRoleListParams extends ListParams {
  enabled?: boolean;
}

export interface SystemMenuListParams extends ListParams {
  type?: MenuNodeType;
}

/* ------------------------------------------------------------------ 权限目录 */

/** 权限树节点：只用于展示层级，提交时只发 permission code。 */
export interface PermissionCatalogNode {
  code: string | null;
  title_zh: string;
  title_en: string;
  children?: PermissionCatalogNode[];
}
