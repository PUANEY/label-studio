import type {
  AccessInfo,
  DeliveryListParams,
  JobListParams,
  ModelListParams,
  ProjectListParams,
  SystemMenuListParams,
  SystemRoleListParams,
  SystemUserListParams,
} from "../types";

export const mzsKeys = {
  all: ["mzs"] as const,
  access: ["mzs", "access"] as const,
  preferences: ["mzs", "preferences"] as const,
  overview: ["mzs", "overview"] as const,
  projects: (params: ProjectListParams) => ["mzs", "projects", params] as const,
  project: (id: number) => ["mzs", "project", id] as const,
  policy: (id: number) => ["mzs", "project", id, "prelabel-policy"] as const,
  binding: (id: number) => ["mzs", "project", id, "model-binding"] as const,
  deliveryFormats: (id: number) => ["mzs", "project", id, "delivery-formats"] as const,
  models: (params: ModelListParams) => ["mzs", "models", params] as const,
  model: (id: number) => ["mzs", "model", id] as const,
  modelCheck: (id: number, checkId: string) => ["mzs", "model", id, "check", checkId] as const,
  modelCompatibility: (modelId: number, projectId: number) =>
    ["mzs", "model", modelId, "compatibility", projectId] as const,
  deliveries: (params: DeliveryListParams) => ["mzs", "deliveries", params] as const,
  delivery: (id: string) => ["mzs", "delivery", id] as const,
  jobs: (params: JobListParams) => ["mzs", "jobs", params] as const,
  job: (id: string) => ["mzs", "job", id] as const,
  users: (params: SystemUserListParams) => ["mzs", "system", "users", params] as const,
  roles: (params: SystemRoleListParams) => ["mzs", "system", "roles", params] as const,
  menus: (params: SystemMenuListParams) => ["mzs", "system", "menus", params] as const,
};

export type MzsScope = Readonly<Pick<AccessInfo, "organization_id" | "user_id">>;

export const deriveMzsScope = (access?: MzsScope): MzsScope | undefined => {
  if (!access) return undefined;
  return { organization_id: access.organization_id, user_id: access.user_id };
};

/** Use the same scope for a query and its invalidations. Without a scope the legacy key is returned. */
export const scopeMzsKey = <Tail extends readonly unknown[]>(key: readonly ["mzs", ...Tail], scope?: MzsScope) => {
  if (!scope) return key;
  return ["mzs", "scope", scope.organization_id, scope.user_id, ...key.slice(1)] as const;
};

/**
 * Project detail key scoped by the account/organization that initiated the read.
 * The legacy `["mzs", "project", id]` prefix is kept so broad invalidations still
 * reach the active detail query, while the scope suffix prevents cross-scope reads.
 */
export const projectDetailKey = (id: number, scope?: MzsScope | null) =>
  scope ? (["mzs", "project", id, "scope", scope.organization_id, scope.user_id] as const) : mzsKeys.project(id);
