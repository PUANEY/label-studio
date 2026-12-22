import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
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

const readPatchedColor = (patch: Record<string, unknown>): string | null | undefined => {
  if (!("color" in patch)) return undefined;
  const value = patch.color;
  return value === null || typeof value === "string" ? value : undefined;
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
  const nativeFreshForDetail = useRef(false);
  const detailQuery = useProject(projectId, {
    enabled: allowed,
    onQueryStart: () => {
      nativeFreshForDetail.current = false;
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
      nativeFreshForDetail.current = false;
      const result = await api.callApi<ProjectNativeFields>("project", {
        params: { pk: projectId },
        suppressError: true,
      });
      if (!result?.$meta?.ok) throw readNativeError(result);
      const { label_config, sampling, show_instruction, expert_instruction, show_collab_predictions, color } = result;
      nativeFreshForDetail.current = true;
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
    const nativeColor = nativeQuery.data.color;
    // MZS detail is authoritative for colour. Only when its latest refresh
    // failed may a native GET from the same round fill the colour; an older
    // native cache must not roll back a newer MZS result or a successful PATCH.
    const detailRefreshFailed = detailQuery.isError && detailQuery.errorUpdatedAt > detailQuery.dataUpdatedAt;
    const useFreshNativeColor = detailRefreshFailed && nativeColor !== undefined && nativeFreshForDetail.current;
    project.color = useFreshNativeColor ? nativeColor : detailQuery.data.project.color;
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
  const writePatchedColor = (color: string | null) => {
    queryClient.setQueryData<ProjectDetail>(mzsKeys.project(projectId), (current) => {
      if (!current) return current;
      if (current.project.color === color) return current;
      return { ...current, project: { ...current.project, color } };
    });
    queryClient.setQueryData<ProjectNativeFields>(nativeKey, (current) => {
      if (!current) return current;
      if (current.color === color) return current;
      return { ...current, color };
    });
  };

  const refreshProject = () => {
    // Background refreshes must not block save completion or save-and-continue.
    // writePatchedColor already committed any explicit colour to both caches.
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
      // Only an explicit colour in this PATCH may write the colour cache. A
      // rename response may carry an older colour after another window changed it.
      const color = readPatchedColor(patch);
      if (color !== undefined) writePatchedColor(color);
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
