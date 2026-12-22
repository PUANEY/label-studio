import type { QueryClient } from "@tanstack/react-query";
import { mzsKeys } from "./keys";
import type { ProjectDetail, ProjectNativeFields } from "../types";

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
  /** Monotonic local revision used to reject stale PATCH responses; not a server concurrency token. */
  revision: number;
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

const writeTrustedProjectColor = (queryClient: QueryClient, projectId: number, color: string | null) => {
  queryClient.setQueryData<ProjectDetail>(mzsKeys.project(projectId), (current) => {
    if (!current || current.project.color === color) return current;
    return { ...current, project: { ...current.project, color } };
  });
};

/** Persist a same-round native fallback so a later double-503 round cannot fall back to the old detail colour. */
export const acceptProjectColorFallback = (
  queryClient: QueryClient,
  state: ProjectColorState,
  projectId: number,
  color: string | null,
) => {
  acceptTrustedProjectColor(state, color);
  writeTrustedProjectColor(queryClient, projectId, color);
};

/**
 * Apply a successful native PATCH. Real ProjectSerializer does not return `version`, so the MZS detail
 * version is preserved; only an explicit colour in this PATCH may write colour, and only if no newer
 * colour was accepted while the PATCH was in flight.
 */
export const applyProjectPatchCaches = (
  queryClient: QueryClient,
  state: ProjectColorState,
  params: {
    projectId: number;
    nativeKey: readonly unknown[];
    patch: Record<string, unknown>;
    baseRevision: number;
  },
) => {
  const canApplyColor = "color" in params.patch && state.revision === params.baseRevision;
  if (canApplyColor) {
    const color = params.patch.color;
    if (color === null || typeof color === "string") acceptTrustedProjectColor(state, color);
  }

  queryClient.setQueryData<ProjectDetail>(mzsKeys.project(params.projectId), (current) => {
    if (!current) return current;
    const nextProject = { ...current.project } as Record<string, unknown>;
    for (const [key, value] of Object.entries(params.patch)) {
      if (value === undefined) continue;
      if (key === "color") {
        if (!canApplyColor) {
          if (state.trustedColor !== undefined) nextProject.color = state.trustedColor;
          continue;
        }
        if (state.trustedColor !== undefined) nextProject.color = state.trustedColor;
        continue;
      }
      if (key in nextProject) nextProject[key] = value;
    }
    return { ...current, project: nextProject as unknown as ProjectDetail["project"] };
  });

  queryClient.setQueryData<ProjectNativeFields>(params.nativeKey, (current) => {
    if (!current) return current;
    const next = { ...current } as Record<string, unknown>;
    for (const [key, value] of Object.entries(params.patch)) {
      if (value === undefined) continue;
      if (key === "color") {
        if (!canApplyColor) {
          if (state.trustedColor !== undefined) next.color = state.trustedColor;
          continue;
        }
        if (state.trustedColor !== undefined) next.color = state.trustedColor;
        continue;
      }
      if (key in next) next[key] = value;
    }
    return next as ProjectNativeFields;
  });
};

/** Apply a successful mock PATCH response with the same stale-colour guard and monotonic version rule. */
export const applyProjectMutationResult = (
  queryClient: QueryClient,
  state: ProjectColorState,
  params: {
    projectId: number;
    nativeKey?: readonly unknown[];
    data: ProjectDetail;
    baseRevision: number;
  },
) => {
  if (state.revision !== params.baseRevision) return false;
  const color = params.data.project.color;
  if (color !== undefined) acceptTrustedProjectColor(state, color);

  queryClient.setQueryData<ProjectDetail>(mzsKeys.project(params.projectId), (current) => {
    if (!current) return params.data;
    const version = Math.max(current.project.version, params.data.project.version ?? current.project.version);
    return {
      ...current,
      ...params.data,
      project: {
        ...current.project,
        ...params.data.project,
        version,
      },
    };
  });

  if (params.nativeKey && color !== undefined) {
    queryClient.setQueryData<ProjectNativeFields>(params.nativeKey, (current) => {
      if (!current) return current;
      if (current.color === color) return current;
      return { ...current, color };
    });
  }
  return true;
};
