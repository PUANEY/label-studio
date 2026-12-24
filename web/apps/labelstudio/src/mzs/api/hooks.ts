/**
 * 定开域 react-query hooks。所有列表/详情的 queryKey 都带 ["mzs", ...] 前缀，
 * 写操作成功后失效对应列表；影响权限的写操作同时失效 access（组织级 access_version 变化即重新拉取）。
 */

import { useCallback, useMemo, useRef, useSyncExternalStore } from "react";
import { useMutation, useQueries, useQuery, useQueryClient, type UseQueryOptions } from "@tanstack/react-query";
import { getResolvedMode, mzsRequest, resolveMode, subscribeMode } from "./index";
import { deriveMzsScope, mzsKeys, projectDetailKey } from "./keys";
import { applyProjectMutationResult, getProjectColorState, mirrorProjectDetailCache } from "./projectColorState";
import type {
  AccessInfo,
  Compatibility,
  CreateProjectInput,
  Delivery,
  DeliveryCreate,
  DeliveryFormats,
  DeliveryListParams,
  Job,
  JobListParams,
  ModelBinding,
  ModelCheckAccepted,
  ModelCheckReport,
  ModelEndpoint,
  ModelListParams,
  ModelWrite,
  PrelabelPolicy,
  PrelabelPolicyWrite,
  ProjectDetail,
  ProjectListParams,
  ProjectSummary,
  PurgeKind,
  PurgePreview,
  Overview,
  Paginated,
  SystemMenuInput,
  SystemMenuListParams,
  SystemRole,
  SystemRoleInput,
  SystemRoleListParams,
  SystemUser,
  SystemUserInput,
  SystemUserListParams,
  UserPreferences,
  MenuNode,
} from "../types";

export { mzsKeys } from "./keys";

const request = <T>(method: string, path: string, options: Parameters<typeof mzsRequest>[2] = {}) =>
  mzsRequest<T>(method, path, options).then((response) => response.data);

/** 当前请求走的是真实后端还是 mock；探测完成前为 null。 */
export const useMzsMode = () => {
  const subscribe = useCallback((listener: () => void) => subscribeMode(listener), []);
  const mode = useSyncExternalStore(subscribe, getResolvedMode, getResolvedMode);
  return { mode, isMock: mode === "mock", isResolved: mode !== null, resolve: resolveMode };
};

export const useAccess = (
  options: Pick<UseQueryOptions<AccessInfo>, "enabled" | "refetchInterval" | "refetchOnWindowFocus"> = {},
) =>
  useQuery({
    queryKey: mzsKeys.access,
    queryFn: () => request<AccessInfo>("GET", "/me/access"),
    staleTime: 60_000,
    retry: false,
    ...options,
  });

export interface Permissions {
  access: AccessInfo | undefined;
  isLoading: boolean;
  isError: boolean;
  permissions: ReadonlySet<string>;
  has: (code: string) => boolean;
  hasAny: (codes: string[]) => boolean;
  hasAll: (codes: string[]) => boolean;
}

/** 权限判断只用于界面展示与预判；真正的授权在服务端。 */
export const usePermissions = (): Permissions => {
  const { data, isLoading, isError } = useAccess();
  const access = isError ? undefined : data;
  const permissions = useMemo(() => new Set(access?.permissions ?? []), [access]);

  return useMemo(
    () => ({
      access,
      isLoading,
      isError,
      permissions,
      has: (code: string) => permissions.has(code),
      hasAny: (codes: string[]) => codes.some((code) => permissions.has(code)),
      hasAll: (codes: string[]) => codes.every((code) => permissions.has(code)),
    }),
    [access, isLoading, isError, permissions],
  );
};

export const usePreferences = () =>
  useQuery({
    queryKey: mzsKeys.preferences,
    queryFn: () => request<UserPreferences>("GET", "/me/preferences"),
    staleTime: 60_000,
    retry: false,
  });

export const useUpdatePreferences = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (patch: Partial<UserPreferences>) =>
      request<UserPreferences>("PATCH", "/me/preferences", { body: patch }),
    onSuccess: (data) => {
      queryClient.setQueryData(mzsKeys.preferences, data);
    },
  });
};

export const useOverview = (options: { enabled?: boolean } = {}) =>
  useQuery({
    queryKey: mzsKeys.overview,
    queryFn: () => request<Overview>("GET", "/overview"),
    enabled: options.enabled ?? true,
    staleTime: 30_000,
    retry: false,
  });

/* ------------------------------------------------------------------ 用户 */

export const useSystemUsers = (params: SystemUserListParams, options: { enabled?: boolean } = {}) =>
  useQuery({
    queryKey: mzsKeys.users(params),
    queryFn: () => request<Paginated<SystemUser>>("GET", "/system/users", { params: { ...params } }),
    enabled: options.enabled ?? true,
    retry: false,
  });

export const useCreateSystemUser = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: SystemUserInput) =>
      request<SystemUser>("POST", "/system/users", { body: input, idempotencyKey: crypto.randomUUID() }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["mzs", "system", "users"] });
      queryClient.invalidateQueries({ queryKey: ["mzs", "system", "roles"] });
      queryClient.invalidateQueries({ queryKey: mzsKeys.access });
    },
  });
};

export const useUpdateSystemUser = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      memberId,
      version,
      patch,
    }: {
      memberId: number;
      version: number;
      patch: Partial<SystemUserInput>;
    }) => request<SystemUser>("PATCH", `/system/users/${memberId}`, { body: patch, ifMatch: version }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["mzs", "system", "users"] });
      queryClient.invalidateQueries({ queryKey: ["mzs", "system", "roles"] });
      queryClient.invalidateQueries({ queryKey: mzsKeys.access });
    },
  });
};

export const useDeleteSystemUser = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ memberId, version }: { memberId: number; version: number }) =>
      request<null>("DELETE", `/system/users/${memberId}`, { idempotencyKey: crypto.randomUUID(), ifMatch: version }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["mzs", "system", "users"] });
      queryClient.invalidateQueries({ queryKey: ["mzs", "system", "roles"] });
      queryClient.invalidateQueries({ queryKey: mzsKeys.access });
    },
  });
};

/* ------------------------------------------------------------------ 角色 */

export const useSystemRoles = (params: SystemRoleListParams, options: { enabled?: boolean } = {}) =>
  useQuery({
    queryKey: mzsKeys.roles(params),
    queryFn: () => request<Paginated<SystemRole>>("GET", "/system/roles", { params: { ...params } }),
    enabled: options.enabled ?? true,
    retry: false,
  });

export const useCreateSystemRole = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: SystemRoleInput) =>
      request<SystemRole>("POST", "/system/roles", { body: input, idempotencyKey: crypto.randomUUID() }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["mzs", "system", "roles"] }),
  });
};

export const useUpdateSystemRole = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, version, patch }: { id: number; version: number; patch: Partial<SystemRoleInput> }) =>
      request<SystemRole>("PATCH", `/system/roles/${id}`, { body: patch, ifMatch: version }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["mzs", "system", "roles"] });
      queryClient.invalidateQueries({ queryKey: mzsKeys.access });
    },
  });
};

export const useDeleteSystemRole = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, version }: { id: number; version: number }) =>
      request<null>("DELETE", `/system/roles/${id}`, { idempotencyKey: crypto.randomUUID(), ifMatch: version }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["mzs", "system", "roles"] }),
  });
};

export const useSaveRolePermissions = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, version, codes }: { id: number; version: number; codes: string[] }) =>
      request<SystemRole>("PUT", `/system/roles/${id}/permissions`, {
        body: { permission_codes: codes },
        ifMatch: version,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["mzs", "system", "roles"] });
      queryClient.invalidateQueries({ queryKey: mzsKeys.access });
    },
  });
};

/* ------------------------------------------------------------------ 菜单 */

export const useSystemMenus = (params: SystemMenuListParams, options: { enabled?: boolean } = {}) =>
  useQuery({
    queryKey: mzsKeys.menus(params),
    queryFn: () => request<Paginated<MenuNode>>("GET", "/system/menus", { params: { ...params } }),
    enabled: options.enabled ?? true,
    retry: false,
  });

export const useCreateSystemMenu = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: SystemMenuInput) =>
      request<MenuNode>("POST", "/system/menus", {
        body: input,
        idempotencyKey: crypto.randomUUID(),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["mzs", "system", "menus"] });
      queryClient.invalidateQueries({ queryKey: mzsKeys.access });
    },
  });
};

export const useUpdateSystemMenu = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, version, patch }: { id: number; version: number; patch: Partial<SystemMenuInput> }) =>
      request<MenuNode>("PATCH", `/system/menus/${id}`, { body: patch, ifMatch: version }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["mzs", "system", "menus"] });
      queryClient.invalidateQueries({ queryKey: mzsKeys.access });
    },
  });
};

export const useDeleteSystemMenu = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, version }: { id: number; version: number }) =>
      request<null>("DELETE", `/system/menus/${id}`, { idempotencyKey: crypto.randomUUID(), ifMatch: version }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["mzs", "system", "menus"] });
      queryClient.invalidateQueries({ queryKey: mzsKeys.access });
    },
  });
};

/* ------------------------------------------------------------------ 项目 */

export const invalidateProject = (
  queryClient: ReturnType<typeof useQueryClient>,
  id?: number,
  scope?: { organization_id: number; user_id: number } | null,
) => {
  const requests = [
    queryClient.invalidateQueries({ queryKey: ["mzs", "projects"] }),
    queryClient.invalidateQueries({ queryKey: mzsKeys.overview }),
  ];
  if (id !== undefined) {
    const effectiveScope = scope ?? deriveMzsScope(queryClient.getQueryData<AccessInfo>(mzsKeys.access)) ?? undefined;
    requests.push(queryClient.invalidateQueries({ queryKey: projectDetailKey(id, effectiveScope), exact: true }));
  }
  return Promise.all(requests);
};

export const useProjects = (params: ProjectListParams, options: { enabled?: boolean } = {}) =>
  useQuery({
    queryKey: mzsKeys.projects(params),
    queryFn: () => request<Paginated<ProjectSummary>>("GET", "/projects", { params: { ...params } }),
    enabled: options.enabled ?? true,
    retry: false,
  });

export const useProject = (
  id: number | undefined,
  options: {
    enabled?: boolean;
    onQueryStart?: (requestId: number) => void;
    onQuerySuccess?: (requestId: number, data: ProjectDetail) => void;
    onQueryError?: (requestId: number) => void;
  } = {},
) => {
  const access = useAccess();
  const scope = deriveMzsScope(access.data);
  const detailKey = projectDetailKey(id ?? 0, scope);
  const requestSeq = useRef(0);
  const queryClient = useQueryClient();
  return useQuery({
    queryKey: detailKey,
    queryFn: async ({ signal }) => {
      const requestId = ++requestSeq.current;
      options.onQueryStart?.(requestId);
      try {
        const data = await request<ProjectDetail>("GET", `/projects/${id}`, { signal });
        if (id !== undefined) mirrorProjectDetailCache(queryClient, id, scope, data);
        options.onQuerySuccess?.(requestId, data);
        return data;
      } catch (error) {
        options.onQueryError?.(requestId);
        throw error;
      }
    },
    enabled: (options.enabled ?? true) && id !== undefined,
    retry: false,
  });
};

/**
 * 创建项目。幂等键由调用方按「提交草稿」持有：同一份内容重试必须复用同一个键，
 * 只有内容变更或明确成功/被拒绝后才换新键，避免超时重试造成重复创建（评审 P0-3）。
 */
export const useCreateProject = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ input, idempotencyKey }: { input: CreateProjectInput; idempotencyKey: string }) =>
      request<ProjectDetail>("POST", "/projects", { body: input, idempotencyKey }),
    onSuccess: () => invalidateProject(queryClient),
  });
};

/**
 * 常规 / 标注配置 / 标注界面的保存。
 * 契约里这些仍走原生项目 PATCH；mock 模式下没有原生后端，改走定开 mock 的同名扩展端点。
 */
export const useUpdateProject = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      version,
      patch,
    }: {
      id: number;
      version: number;
      patch: Partial<{
        title: string;
        description: string;
        color: string | null;
        label_config: string;
        sampling: string;
      }>;
      colorStateKey?: string;
      detailKey?: readonly unknown[];
      scope?: { organization_id: number; user_id: number } | null;
      nativeKey?: readonly unknown[];
    }) => request<ProjectDetail>("PATCH", `/projects/${id}`, { body: patch, ifMatch: version }),
    onSuccess: (data, variables) => {
      // Commit the successful PATCH response before refreshing. If a background
      // GET hangs, the form still keeps the new colour/version and a second save
      // uses the new version instead of the stale If-Match value. Mock responses
      // carry the server version, so a newer read is never overwritten by an old PATCH.
      const detailKey =
        variables.detailKey ??
        projectDetailKey(
          data.project.id,
          variables.scope ?? deriveMzsScope(queryClient.getQueryData<AccessInfo>(mzsKeys.access)),
        );
      if (variables.colorStateKey !== undefined) {
        const colorState = getProjectColorState(queryClient, variables.colorStateKey);
        applyProjectMutationResult(queryClient, colorState, {
          projectId: data.project.id,
          detailKey,
          scope: variables.scope,
          ...(variables.nativeKey !== undefined ? { nativeKey: variables.nativeKey } : {}),
          data,
        });
      } else {
        queryClient.setQueryData<ProjectDetail>(detailKey, data);
        mirrorProjectDetailCache(queryClient, data.project.id, variables.scope, data);
      }
      // Do not make mutation completion wait on list/overview/detail refetches;
      // a hung GET must not leave the project form saving forever.
      void invalidateProject(queryClient, data.project.id, variables.scope).catch(() => undefined);
    },
  });
};

export const useStartWorkbench = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, taskId }: { id: number; taskId?: number }) =>
      request<{ project_id: number; started_at: string }>("POST", `/projects/${id}/workbench/start`, {
        body: taskId === undefined ? {} : { task_id: taskId },
      }),
    onSuccess: (data) => invalidateProject(queryClient, data.project_id),
  });
};

export const usePurgePreview = () =>
  useMutation({
    mutationFn: ({ id, kind }: { id: number; kind: PurgeKind }) =>
      request<PurgePreview>("POST", `/projects/${id}/purge-preview`, { body: { kind } }),
  });

export const useSubmitPurge = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      version,
      confirmToken,
      projectName,
    }: {
      id: number;
      version: number;
      confirmToken: string;
      projectName: string;
    }) =>
      request<Job>("POST", `/projects/${id}/purges`, {
        body: { confirm_token: confirmToken, project_name: projectName },
        idempotencyKey: crypto.randomUUID(),
        ifMatch: version,
      }),
    onSuccess: (job) => invalidateProject(queryClient, job.project_id ?? undefined),
  });
};

export const usePrelabelPolicy = (id: number | undefined, options: { enabled?: boolean } = {}) =>
  useQuery({
    queryKey: mzsKeys.policy(id ?? 0),
    queryFn: () => request<PrelabelPolicy>("GET", `/projects/${id}/prelabel-policy`),
    enabled: (options.enabled ?? true) && id !== undefined,
    retry: false,
  });

export const useUpdatePrelabelPolicy = () => {
  const queryClient = useQueryClient();
  const access = useAccess();
  const scope = deriveMzsScope(access.data);
  return useMutation({
    mutationFn: ({ id, version, policy }: { id: number; version: number; policy: PrelabelPolicyWrite }) =>
      request<PrelabelPolicy>("PUT", `/projects/${id}/prelabel-policy`, { body: policy, ifMatch: version }),
    onSuccess: (_policy, variables) => {
      queryClient.invalidateQueries({ queryKey: mzsKeys.policy(variables.id) });
      void invalidateProject(queryClient, variables.id, scope).catch(() => undefined);
    },
  });
};

export type PrelabelScope = "unlabeled_without_prediction" | "selected" | "unlabeled" | "all";

export interface PrelabelPreviewResult {
  total: number;
  unlabeled: number;
  unlabeled_without_prediction: number;
  selected: number;
  eligible: number;
  policy_version: number;
  model_version: string;
}

export const usePrelabelPreview = () =>
  useMutation({
    mutationFn: ({
      id,
      scope,
      taskIds,
      overwrite,
    }: {
      id: number;
      scope: PrelabelScope;
      taskIds?: number[];
      overwrite: boolean;
    }) =>
      request<PrelabelPreviewResult>("POST", `/projects/${id}/prelabels/preview`, {
        body: taskIds === undefined ? { scope, overwrite } : { scope, task_ids: taskIds, overwrite },
      }),
  });

export const useSubmitPrelabel = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      scope,
      taskIds,
      overwrite,
      policyVersion,
    }: {
      id: number;
      scope: PrelabelScope;
      taskIds?: number[];
      overwrite: boolean;
      policyVersion: number;
    }) =>
      request<Job>("POST", `/projects/${id}/prelabels`, {
        body:
          taskIds === undefined
            ? { scope, overwrite, policy_version: policyVersion }
            : { scope, task_ids: taskIds, overwrite, policy_version: policyVersion },
        idempotencyKey: crypto.randomUUID(),
      }),
    onSuccess: (job) => invalidateProject(queryClient, job.project_id ?? undefined),
  });
};

export const useModels = (params: ModelListParams = {}, options: { enabled?: boolean } = {}) =>
  useQuery({
    queryKey: mzsKeys.models(params),
    queryFn: () => request<Paginated<ModelEndpoint>>("GET", "/models", { params: { ...params } }),
    enabled: options.enabled ?? true,
    retry: false,
  });

export const useModel = (id: number | undefined, options: { enabled?: boolean } = {}) =>
  useQuery({
    queryKey: mzsKeys.model(id ?? 0),
    queryFn: () => request<ModelEndpoint>("GET", `/models/${id}`),
    enabled: (options.enabled ?? true) && id !== undefined,
    retry: false,
  });

export const useCreateModel = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: ModelWrite) =>
      request<ModelEndpoint>("POST", "/models", { body: input, idempotencyKey: crypto.randomUUID() }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["mzs", "models"] }),
  });
};

export const useUpdateModel = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, version, patch }: { id: number; version: number; patch: ModelWrite }) =>
      request<ModelEndpoint>("PATCH", `/models/${id}`, { body: patch, ifMatch: version }),
    onSuccess: (model) => {
      queryClient.invalidateQueries({ queryKey: ["mzs", "models"] });
      queryClient.invalidateQueries({ queryKey: mzsKeys.model(model.id) });
    },
  });
};

export const useDeleteModel = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, version }: { id: number; version: number }) =>
      request<null>("DELETE", `/models/${id}`, { idempotencyKey: crypto.randomUUID(), ifMatch: version }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["mzs", "models"] }),
  });
};

/** 连通测试：受理后拿到 check_id，再按 check_id 读取结果。 */
export const useStartModelCheck = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      request<ModelCheckAccepted>("POST", `/models/${id}/checks`, { idempotencyKey: crypto.randomUUID() }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["mzs", "models"] }),
  });
};

export const useModelCheck = (
  id: number | undefined,
  checkId: string | undefined,
  options: { enabled?: boolean } = {},
) =>
  useQuery({
    queryKey: mzsKeys.modelCheck(id ?? 0, checkId ?? ""),
    queryFn: () => request<ModelCheckReport>("GET", `/models/${id}/checks/${checkId}`),
    enabled: (options.enabled ?? true) && id !== undefined && !!checkId,
    retry: false,
    // 只在测试未结束时轮询。
    refetchInterval: (report?: ModelCheckReport) =>
      report && ["queued", "running"].includes(report.status) ? 2000 : false,
  });

export const useCheckCompatibility = () =>
  useMutation({
    mutationFn: ({
      id,
      projectId,
      labelConfig,
      labelMap,
    }: {
      id: number;
      projectId?: number;
      labelConfig?: string;
      labelMap?: Record<string, string>;
    }) =>
      request<Compatibility>("POST", `/models/${id}/compatibility`, {
        body: {
          ...(projectId === undefined ? {} : { project_id: projectId }),
          ...(labelConfig === undefined ? {} : { label_config: labelConfig }),
          ...(labelMap === undefined ? {} : { label_map: labelMap }),
        },
      }),
  });

/** Pre-check each selectable project so incompatible bindings are disabled with their reason. */
export const useModelProjectCompatibilities = (
  modelId: number | undefined,
  projectIds: readonly number[],
  options: { enabled?: boolean } = {},
) =>
  useQueries({
    queries: projectIds.map((projectId) => ({
      queryKey: mzsKeys.modelCompatibility(modelId ?? 0, projectId),
      queryFn: async () => {
        const compatibility = await request<Compatibility>("POST", `/models/${modelId}/compatibility`, {
          body: { project_id: projectId },
        });
        let alreadyBound = false;
        if (!compatibility.compatible) {
          const binding = await request<ModelBinding | null>("GET", `/projects/${projectId}/model-binding`);
          alreadyBound = binding?.model_id === modelId;
        }
        return { compatibility, alreadyBound };
      },
      enabled: (options.enabled ?? true) && modelId !== undefined,
      retry: false,
    })),
  });

/* ------------------------------------------------------------------ 项目绑定 */

export const useProjectModelBinding = (id: number | undefined, options: { enabled?: boolean } = {}) =>
  useQuery({
    queryKey: mzsKeys.binding(id ?? 0),
    queryFn: () => request<ModelBinding | null>("GET", `/projects/${id}/model-binding`),
    enabled: (options.enabled ?? true) && id !== undefined,
    retry: false,
  });

export const useUpdateModelBinding = () => {
  const queryClient = useQueryClient();
  const access = useAccess();
  const scope = deriveMzsScope(access.data);
  return useMutation({
    mutationFn: (
      variables: { id: number; projectVersion: number } & (
        | { modelId: null }
        | { modelId: number; labelMap: Record<string, string>; expectedEndpointRevision: number }
      ),
    ) =>
      request<ModelBinding | null>("PUT", `/projects/${variables.id}/model-binding`, {
        ifMatch: variables.projectVersion,
        body:
          variables.modelId === null
            ? { model_id: null }
            : {
                model_id: variables.modelId,
                label_map: variables.labelMap,
                expected_endpoint_revision: variables.expectedEndpointRevision,
              },
      }),
    onSuccess: (_binding, variables) => {
      queryClient.invalidateQueries({ queryKey: mzsKeys.binding(variables.id) });
      void invalidateProject(queryClient, variables.id, scope).catch(() => undefined);
      queryClient.invalidateQueries({ queryKey: ["mzs", "models"] });
    },
  });
};

/* ------------------------------------------------------------------ 数据集交付 */

export const useDeliveryFormats = (projectId: number | undefined, options: { enabled?: boolean } = {}) =>
  useQuery({
    queryKey: mzsKeys.deliveryFormats(projectId ?? 0),
    queryFn: () => request<DeliveryFormats>("GET", `/projects/${projectId}/delivery-formats`),
    enabled: (options.enabled ?? true) && projectId !== undefined,
    retry: false,
  });

export const useDeliveries = (params: DeliveryListParams = {}, options: { enabled?: boolean } = {}) =>
  useQuery({
    queryKey: mzsKeys.deliveries(params),
    queryFn: () => request<Paginated<Delivery>>("GET", "/deliveries", { params: { ...params } }),
    enabled: options.enabled ?? true,
    retry: false,
  });

export const useDelivery = (id: string | undefined, options: { enabled?: boolean } = {}) =>
  useQuery({
    queryKey: mzsKeys.delivery(id ?? ""),
    queryFn: () => request<Delivery>("GET", `/deliveries/${id}`),
    enabled: (options.enabled ?? true) && !!id,
    retry: false,
  });

export const useCreateDelivery = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: DeliveryCreate) =>
      request<{ delivery: Delivery; job: Job }>("POST", "/deliveries", {
        body: input,
        idempotencyKey: crypto.randomUUID(),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["mzs", "deliveries"] });
      queryClient.invalidateQueries({ queryKey: ["mzs", "jobs"] });
    },
  });
};

export const useDeleteDelivery = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => request<null>("DELETE", `/deliveries/${id}`, { idempotencyKey: crypto.randomUUID() }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["mzs", "deliveries"] });
      queryClient.invalidateQueries({ queryKey: ["mzs", "jobs"] });
    },
  });
};

/* ------------------------------------------------------------------ 任务中心 */

export const useJobs = (params: JobListParams = {}, options: { enabled?: boolean } = {}) =>
  useQuery({
    queryKey: mzsKeys.jobs(params),
    queryFn: () => request<Paginated<Job>>("GET", "/jobs", { params: { ...params } }),
    enabled: options.enabled ?? true,
    retry: false,
    // 只在页面可见时轮询：有活动任务 3 秒，空闲退避到 10 秒（契约 §6.1）。
    refetchInterval: (data?: Paginated<Job>) => {
      if (typeof document !== "undefined" && document.hidden) return false;
      const active = (data?.results ?? []).some((job) =>
        ["queued", "running", "pausing", "paused", "canceling"].includes(job.state),
      );
      return active ? 3000 : 10000;
    },
  });

export const useJobAction = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, action, version }: { id: string; action: Job["allowed_actions"][number]; version?: number }) =>
      request<Job>("POST", `/jobs/${id}/actions`, {
        body: { action },
        ...(version === undefined ? {} : { ifMatch: version }),
        ...(action === "retry" ? { idempotencyKey: crypto.randomUUID() } : {}),
      }),
    onSuccess: (job) => {
      queryClient.invalidateQueries({ queryKey: ["mzs", "jobs"] });
      queryClient.invalidateQueries({ queryKey: mzsKeys.job(job.id) });
      if (job.result_ref?.type === "delivery") {
        queryClient.invalidateQueries({ queryKey: ["mzs", "deliveries"] });
      }
    },
  });
};

export const useDismissTerminalJobs = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      request<{ dismissed_count: number }>("POST", "/jobs/dismiss-terminal", {
        idempotencyKey: crypto.randomUUID(),
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["mzs", "jobs"] }),
  });
};

/** 维护任务进度：仅在页面可见且任务未终态时轮询。 */
export const useJob = (id: string | undefined, options: { enabled?: boolean } = {}) =>
  useQuery({
    queryKey: mzsKeys.job(id ?? ""),
    queryFn: () => request<Job>("GET", `/jobs/${id}`),
    enabled: (options.enabled ?? true) && !!id,
    retry: false,
    // react-query v4：回调第一个参数是当前数据。
    refetchInterval: (job?: Job) =>
      job && ["queued", "running", "pausing", "paused", "canceling"].includes(job.state) ? 3000 : false,
  });
