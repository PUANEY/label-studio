import type { QueryClient } from "@tanstack/react-query";
import { deriveMzsScope, mzsKeys, scopeMzsKey, type MzsScope } from "./keys";
import type { AccessInfo, ProjectDetail, ProjectNativeFields } from "../types";

export type ProjectDetailStatus = "idle" | "pending" | "success" | "error";

export interface ProjectColorState {
  nextRound: number;
  activeDetailRound: number;
  detailStatus: ProjectDetailStatus;
  failedDetailRound: number | null;
  nextNativeId: number;
  nativeSuccess: {
    nativeId: number;
    detailRound: number;
    color?: string | null;
  } | null;
  /** Last colour accepted from a successful MZS detail read, a same-round native fallback, or a committed PATCH. */
  trustedColor: string | null | undefined;
  /** Monotonic local change counter for memo invalidation; never used to order server writes. */
  revision: number;
  /** A real native PATCH succeeded but no subsequent MZS/native read has confirmed the stored colour yet. */
  colorPendingConfirmation: boolean;
}

const colorStateStores = new WeakMap<QueryClient, Map<string, ProjectColorState>>();

export const projectColorStateKey = (projectId: number, scope?: { organization_id: number; user_id: number } | null) =>
  `${scope?.organization_id ?? "anon"}:${scope?.user_id ?? "anon"}:project:${projectId}`;

export const getProjectColorState = (client: QueryClient, key: string): ProjectColorState => {
  let store = colorStateStores.get(client);
  if (!store) {
    store = new Map();
    colorStateStores.set(client, store);
  }
  const existing = store.get(key);
  if (existing) return existing;
  const created: ProjectColorState = {
    nextRound: 0,
    activeDetailRound: 0,
    detailStatus: "idle",
    failedDetailRound: null,
    nextNativeId: 0,
    nativeSuccess: null,
    trustedColor: undefined,
    revision: 0,
    colorPendingConfirmation: false,
  };
  store.set(key, created);
  return created;
};

export const acceptTrustedProjectColor = (state: ProjectColorState, color: string | null): boolean => {
  if (state.trustedColor === color) return false;
  state.trustedColor = color;
  state.revision += 1;
  return true;
};

const activeScope = (queryClient: QueryClient): MzsScope | undefined =>
  deriveMzsScope(queryClient.getQueryData<AccessInfo>(mzsKeys.access));

const isActiveScope = (queryClient: QueryClient, scope?: MzsScope | null) => {
  if (!scope) return false;
  const current = activeScope(queryClient);
  return (
    current !== undefined && current.organization_id === scope.organization_id && current.user_id === scope.user_id
  );
};

/**
 * Keep the legacy unscoped detail entry in step with the active scope's scoped entry.
 * It is only a compatibility mirror: every read/write/invalidation in the settings
 * controller targets `detailKey`, so another account/organization never reads it.
 */
export const mirrorProjectDetailCache = (
  queryClient: QueryClient,
  projectId: number,
  scope: MzsScope | null | undefined,
  data: ProjectDetail,
) => {
  if (!scope) return;
  queryClient.setQueryData<ProjectDetail>(scopeMzsKey(mzsKeys.project(projectId), scope), data);
  if (!isActiveScope(queryClient, scope)) return;
  queryClient.setQueryData<ProjectDetail>(mzsKeys.project(projectId), data);
};

const writeProjectDetailCache = (
  queryClient: QueryClient,
  target: { projectId: number; detailKey: readonly unknown[]; scope?: MzsScope | null },
  updater: (current: ProjectDetail | undefined) => ProjectDetail | undefined,
) => {
  const next = queryClient.setQueryData<ProjectDetail>(target.detailKey, updater);
  if (next !== undefined && target.scope) {
    queryClient.setQueryData<ProjectDetail>(scopeMzsKey(mzsKeys.project(target.projectId), target.scope), next);
    if (isActiveScope(queryClient, target.scope)) {
      queryClient.setQueryData<ProjectDetail>(mzsKeys.project(target.projectId), next);
    }
  }
  return next;
};

const writeTrustedProjectColor = (
  queryClient: QueryClient,
  target: { projectId: number; detailKey: readonly unknown[]; scope?: MzsScope | null },
  color: string | null,
) => {
  writeProjectDetailCache(queryClient, target, (current) => {
    if (!current || current.project.color === color) return current;
    return { ...current, project: { ...current.project, color } };
  });
};

/** Persist a same-round native fallback so a later double-503 round cannot fall back to the old detail colour. */
export const acceptProjectColorFallback = (
  queryClient: QueryClient,
  state: ProjectColorState,
  params: {
    projectId: number;
    detailKey: readonly unknown[];
    scope?: MzsScope | null;
    color: string | null;
  },
) => {
  acceptTrustedProjectColor(state, params.color);
  state.colorPendingConfirmation = false;
  writeTrustedProjectColor(queryClient, params, params.color);
};

/**
 * Apply a successful native PATCH. Real ProjectSerializer does not return `version`, so the MZS detail
 * version is preserved. A completed PATCH is a server write, not an old receipt: a read that happened
 * while the PATCH was in flight cannot be ordered against that write using local revision numbers.
 * Always commit the PATCH colour, mark it pending confirmation, and let the follow-up reads confirm it.
 */
export const applyProjectPatchCaches = (
  queryClient: QueryClient,
  state: ProjectColorState,
  params: {
    projectId: number;
    detailKey: readonly unknown[];
    scope?: MzsScope | null;
    nativeKey: readonly unknown[];
    patch: Record<string, unknown>;
  },
) => {
  if ("color" in params.patch) {
    const color = params.patch.color;
    if (color === null || typeof color === "string") {
      acceptTrustedProjectColor(state, color);
      state.colorPendingConfirmation = true;
    }
  }

  const writePatch = (current: Record<string, unknown> | undefined): Record<string, unknown> | undefined => {
    if (!current) return current;
    const next: Record<string, unknown> = { ...current };
    for (const [key, value] of Object.entries(params.patch)) {
      if (value === undefined) continue;
      if (key === "color") {
        if (state.trustedColor !== undefined) next.color = state.trustedColor;
        else if (value === null || typeof value === "string") next.color = value;
        continue;
      }
      if (key in next) next[key] = value;
    }
    return next;
  };

  writeProjectDetailCache(queryClient, params, (current) => {
    if (!current) return current;
    const nextProject = writePatch({ ...current.project } as Record<string, unknown>);
    if (!nextProject) return current;
    return { ...current, project: nextProject as unknown as ProjectDetail["project"] };
  });

  queryClient.setQueryData<ProjectNativeFields>(params.nativeKey, (current) => {
    if (!current) return current;
    const next = writePatch({ ...current } as Record<string, unknown>);
    return next as ProjectNativeFields;
  });
};

/** Apply a successful mock PATCH response; mock responses carry the server version, so version can order them. */
export const applyProjectMutationResult = (
  queryClient: QueryClient,
  state: ProjectColorState,
  params: {
    projectId: number;
    detailKey: readonly unknown[];
    scope?: MzsScope | null;
    nativeKey?: readonly unknown[];
    data: ProjectDetail;
  },
) => {
  const current = queryClient.getQueryData<ProjectDetail>(params.detailKey);
  const incomingVersion = params.data.project.version;
  if (current && incomingVersion !== undefined && current.project.version > incomingVersion) {
    return false;
  }

  const color = params.data.project.color;
  if (color !== undefined) acceptTrustedProjectColor(state, color);
  state.colorPendingConfirmation = false;

  writeProjectDetailCache(queryClient, params, (existing) => {
    if (!existing) return params.data;
    const version = Math.max(existing.project.version, incomingVersion ?? existing.project.version);
    return {
      ...existing,
      ...params.data,
      project: {
        ...existing.project,
        ...params.data.project,
        version,
      },
    };
  });

  if (params.nativeKey && color !== undefined) {
    queryClient.setQueryData<ProjectNativeFields>(params.nativeKey, (currentNative) => {
      if (!currentNative) return currentNative;
      if (currentNative.color === color) return currentNative;
      return { ...currentNative, color };
    });
  }
  return true;
};
