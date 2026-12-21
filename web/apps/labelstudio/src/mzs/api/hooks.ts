/**
 * 定开域 react-query hooks。所有列表/详情的 queryKey 都带 ["mzs", ...] 前缀，
 * 写操作成功后失效对应列表；影响权限的写操作同时失效 access（组织级 access_version 变化即重新拉取）。
 */

import { useCallback, useMemo, useSyncExternalStore } from "react";
import { useMutation, useQuery, useQueryClient, type UseQueryOptions } from "@tanstack/react-query";
import { getResolvedMode, mzsRequest, resolveMode, subscribeMode } from "./index";
import type {
  AccessInfo,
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

export const mzsKeys = {
  all: ["mzs"] as const,
  access: ["mzs", "access"] as const,
  preferences: ["mzs", "preferences"] as const,
  overview: ["mzs", "overview"] as const,
  users: (params: SystemUserListParams) => ["mzs", "system", "users", params] as const,
  roles: (params: SystemRoleListParams) => ["mzs", "system", "roles", params] as const,
  menus: (params: SystemMenuListParams) => ["mzs", "system", "menus", params] as const,
};

const request = <T>(method: string, path: string, options: Parameters<typeof mzsRequest>[2] = {}) =>
  mzsRequest<T>(method, path, options).then((response) => response.data);

/** 当前请求走的是真实后端还是 mock；探测完成前为 null。 */
export const useMzsMode = () => {
  const subscribe = useCallback((listener: () => void) => subscribeMode(listener), []);
  const mode = useSyncExternalStore(subscribe, getResolvedMode, getResolvedMode);
  return { mode, isMock: mode === "mock", isResolved: mode !== null, resolve: resolveMode };
};

export const useAccess = (options: Pick<UseQueryOptions<AccessInfo>, "enabled"> = {}) =>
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
  const permissions = useMemo(() => new Set(data?.permissions ?? []), [data]);

  return useMemo(
    () => ({
      access: data,
      isLoading,
      isError,
      permissions,
      has: (code: string) => permissions.has(code),
      hasAny: (codes: string[]) => codes.some((code) => permissions.has(code)),
      hasAll: (codes: string[]) => codes.every((code) => permissions.has(code)),
    }),
    [data, isLoading, isError, permissions],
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
