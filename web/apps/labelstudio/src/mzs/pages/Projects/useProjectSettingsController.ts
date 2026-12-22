import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useAPI } from "../../../providers/ApiProvider";
import { MzsApiError } from "../../api/client";
import {
  invalidateProject,
  mzsKeys,
  useAccess,
  useMzsMode,
  useProject,
  useUpdatePrelabelPolicy,
  useUpdateProject,
} from "../../api/hooks";
import { deriveMzsScope, scopeMzsKey } from "../../api/keys";
import { useErrorMessage } from "../../components/StateViews";
import { useI18n } from "../../i18n";
import { navigationPriority, useNavigationGuard } from "../../routes/navigation";
import type { ProjectDetail, ProjectNativeFields } from "../../types";
import { useMzsAntApp } from "../../ui";

export const SETTINGS_TABS = ["general", "config", "interface", "prelabel", "danger"] as const;
export type SettingsTab = (typeof SETTINGS_TABS)[number];
const normalizeTab = (tab?: string) => SETTINGS_TABS.find((key) => key === tab) ?? "general";

type PendingAction =
  | { kind: "tab"; tab: SettingsTab }
  | { kind: "close" }
  | { kind: "navigation"; resolve: (allow: boolean) => void };

interface Options {
  projectId: number;
  onClose?: () => void;
  onProjectSaved?: () => void;
  tab?: string;
  onTabChange?: (tab: SettingsTab) => void;
}

const readNativeError = (
  response: { status?: number; error?: string; response?: Record<string, unknown> } | undefined,
) =>
  new MzsApiError({
    status: response?.status ?? 0,
    code: String(response?.response?.code ?? ""),
    message: String(response?.response?.detail ?? response?.error ?? ""),
  });

interface ColorRequestState {
  nextRound: number;
  activeDetailRound: number;
  failedDetailRound: number | null;
  nextNativeId: number;
  nativeSuccess: {
    nativeId: number;
    detailRound: number;
    color?: string | null;
  } | null;
}

const colorRequestStates = new WeakMap<QueryClient, ColorRequestState>();

const getColorRequestState = (client: QueryClient): ColorRequestState => {
  const existing = colorRequestStates.get(client);
  if (existing) return existing;
  const created: ColorRequestState = {
    nextRound: 0,
    activeDetailRound: 0,
    failedDetailRound: null,
    nextNativeId: 0,
    nativeSuccess: null,
  };
  colorRequestStates.set(client, created);
  return created;
};

const readResultVersion = (result: unknown): number | undefined => {
  if (!result || typeof result !== "object") return undefined;
  const record = result as { version?: unknown; project?: { version?: unknown } };
  if (typeof record.version === "number" && Number.isFinite(record.version)) return record.version;
  const nested = record.project?.version;
  return typeof nested === "number" && Number.isFinite(nested) ? nested : undefined;
};

export function useProjectSettingsController({
  projectId,
  onClose,
  onProjectSaved,
  tab: urlTab,
  onTabChange,
}: Options) {
  const { t } = useI18n();
  const { message } = useMzsAntApp();
  const errorMessage = useErrorMessage();
  const api = useAPI();
  const queryClient = useQueryClient();
  const { isMock } = useMzsMode();
  const access = useAccess();
  const allowed = access.data?.permissions.includes("projects.change") ?? false;
  const colorRequestState = getColorRequestState(queryClient);
  const detailRounds = useRef(new Map<number, number>());
  const detailQuery = useProject(projectId, {
    enabled: allowed,
    onQueryStart: (requestId) => {
      const round = ++colorRequestState.nextRound;
      colorRequestState.activeDetailRound = round;
      detailRounds.current.set(requestId, round);
    },
    onQuerySuccess: (requestId) => {
      const round = detailRounds.current.get(requestId);
      detailRounds.current.delete(requestId);
      if (round !== undefined && colorRequestState.failedDetailRound === round) {
        colorRequestState.failedDetailRound = null;
      }
    },
    onQueryError: (requestId) => {
      const round = detailRounds.current.get(requestId);
      detailRounds.current.delete(requestId);
      if (round !== undefined && round === colorRequestState.activeDetailRound) {
        colorRequestState.failedDetailRound = round;
      }
    },
  });
  const updateProject = useUpdateProject();
  const updatePolicy = useUpdatePrelabelPolicy();

  const [localTab, setLocalTab] = useState<SettingsTab>("general");
  const tab = onTabChange ? normalizeTab(urlTab) : localTab;
  const [pending, setPending] = useState<PendingAction | null>(null);
  const pendingRef = useRef<PendingAction | null>(null);
  const dirty = useRef(false);
  const busy = useRef(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const saveRef = useRef<(() => Promise<boolean>) | null>(null);
  const setDirty = useCallback((value: boolean) => {
    dirty.current = value;
  }, []);
  const registerSave = useCallback((save: (() => Promise<boolean>) | null) => {
    saveRef.current = save;
  }, []);
  const updatePending = (action: PendingAction | null) => {
    pendingRef.current = action;
    setPending(action);
  };

  useNavigationGuard(navigationPriority.settings, () => {
    if (busy.current || pendingRef.current) return false;
    if (!dirty.current) return;
    return new Promise<boolean>((resolve) => updatePending({ kind: "navigation", resolve }));
  });
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (!dirty.current && !busy.current) return;
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, []);

  // The MZS detail endpoint supplies a summary. The native SDK provides editable fields.
  const nativeKey = scopeMzsKey([...mzsKeys.project(projectId), "settings"], deriveMzsScope(access.data));
  const nativeQuery = useQuery({
    queryKey: nativeKey,
    enabled: allowed && !isMock && !!detailQuery.data,
    retry: false,
    queryFn: async () => {
      const nativeId = ++colorRequestState.nextNativeId;
      const detailRound = colorRequestState.activeDetailRound;
      const result = await api.callApi<ProjectNativeFields>("project", {
        params: { pk: projectId },
        suppressError: true,
      });
      if (!result?.$meta?.ok) throw readNativeError(result);
      const { label_config, sampling, show_instruction, expert_instruction, show_collab_predictions, color } = result;
      if (!colorRequestState.nativeSuccess || nativeId >= colorRequestState.nativeSuccess.nativeId) {
        colorRequestState.nativeSuccess = {
          nativeId,
          detailRound,
          ...(color !== undefined ? { color } : {}),
        };
      }
      return {
        label_config,
        sampling,
        show_instruction,
        expert_instruction,
        show_collab_predictions,
        ...(color !== undefined ? { color } : {}),
      };
    },
  });
  const detail = useMemo(() => {
    if (!allowed || !detailQuery.data) return undefined;
    if (isMock) return detailQuery.data;
    if (!nativeQuery.data) return undefined;
    const project = { ...detailQuery.data.project, ...nativeQuery.data };
    // MZS detail is authoritative for colour. Only when its latest refresh
    // failed may a native GET from the same request round fill the colour. A
    // slow native response from an earlier round is not same-round evidence and
    // must not roll back the last trusted MZS/PATCH colour.
    const detailRefreshFailed = detailQuery.isError && detailQuery.errorUpdatedAt > detailQuery.dataUpdatedAt;
    const nativeSuccess = colorRequestState.nativeSuccess;
    const nativeFallbackColor =
      detailRefreshFailed &&
      colorRequestState.failedDetailRound !== null &&
      nativeSuccess?.detailRound === colorRequestState.failedDetailRound &&
      nativeSuccess.color !== undefined
        ? nativeSuccess.color
        : undefined;
    project.color = nativeFallbackColor !== undefined ? nativeFallbackColor : detailQuery.data.project.color;
    return { ...detailQuery.data, project };
  }, [
    allowed,
    detailQuery.data,
    detailQuery.dataUpdatedAt,
    detailQuery.errorUpdatedAt,
    detailQuery.isError,
    nativeQuery.data,
    nativeQuery.dataUpdatedAt,
    isMock,
  ]);
  const applyPatchedProject = (patch: Record<string, unknown>, version?: number) => {
    queryClient.setQueryData<ProjectDetail>(mzsKeys.project(projectId), (current) => {
      if (!current) return current;
      const nextProject = { ...current.project } as Record<string, unknown>;
      for (const [key, value] of Object.entries(patch)) {
        if (value !== undefined && key in nextProject) nextProject[key] = value;
      }
      if (version !== undefined) nextProject.version = version;
      return { ...current, project: nextProject as ProjectDetail["project"] };
    });
    queryClient.setQueryData<ProjectNativeFields>(nativeKey, (current) => {
      if (!current) return current;
      const next = { ...current } as Record<string, unknown>;
      for (const [key, value] of Object.entries(patch)) {
        if (value !== undefined && key in next) next[key] = value;
      }
      return next as ProjectNativeFields;
    });
  };

  const refreshProject = () => {
    // Background refreshes must not block save completion or save-and-continue.
    // applyPatchedProject already committed the submitted fields and version.
    void invalidateProject(queryClient, projectId).catch(() => undefined);
    void queryClient.invalidateQueries({ queryKey: nativeKey }).catch(() => undefined);
  };

  const saveProject = async (patch: Record<string, unknown>) => {
    if (!detail) return false;
    if (isMock) {
      await updateProject.mutateAsync({ id: projectId, version: detail.project.version, patch });
    } else {
      const result = await api.callApi("updateProject", {
        params: { pk: projectId },
        body: patch,
        suppressError: true,
      });
      if (!result?.$meta?.ok) throw readNativeError(result);
      // Commit the successful PATCH's submitted fields and returned version
      // before refreshing, so a hung GET cannot leave a stale version/colour.
      applyPatchedProject(patch, readResultVersion(result));
      refreshProject();
    }
    // A host refresh failure does not undo a successful write.
    if (onProjectSaved)
      void Promise.resolve()
        .then(onProjectSaved)
        .catch(() => undefined);
    return true;
  };

  const proceed = (action: PendingAction) => {
    updatePending(null);
    setSaveError(null);
    setDirty(false);
    if (action.kind === "navigation") action.resolve(true);
    else if (action.kind === "close") onClose?.();
    else if (onTabChange) onTabChange(action.tab);
    else setLocalTab(action.tab);
  };
  const cancelPending = () => {
    if (busy.current || !pendingRef.current) return;
    if (pendingRef.current.kind === "navigation") pendingRef.current.resolve(false);
    updatePending(null);
  };
  const request = (action: PendingAction) => {
    if (busy.current || pendingRef.current) return;
    if (dirty.current) updatePending(action);
    else proceed(action);
  };
  const save = async (continueAfterSave = false) => {
    if (!allowed || busy.current || !saveRef.current) return;
    const action = continueAfterSave ? pendingRef.current : null;
    busy.current = true;
    setSaving(true);
    setSaveError(null);
    let saved = false;
    try {
      saved = await saveRef.current();
      if (!saved) setSaveError(t("settings.fixBeforeSave"));
    } catch (error) {
      setSaveError(errorMessage(error));
    } finally {
      busy.current = false;
      setSaving(false);
    }
    if (!saved) return;
    message.success(t("settings.saved"));
    setDirty(false);
    if (action) proceed(action);
  };

  return {
    access,
    allowed,
    detail,
    detailQuery,
    nativeQuery,
    tab,
    setDirty,
    save,
    saving,
    saveError,
    updatePolicy,
    registerSave,
    saveProject,
    pending,
    cancelPending,
    requestTab: (next: SettingsTab) => {
      if (next !== tab) request({ kind: "tab", tab: next });
    },
    requestClose: () => request({ kind: "close" }),
    discard: () => {
      if (!busy.current && pendingRef.current) proceed(pendingRef.current);
    },
  };
}

export type ProjectSettingsController = ReturnType<typeof useProjectSettingsController>;
