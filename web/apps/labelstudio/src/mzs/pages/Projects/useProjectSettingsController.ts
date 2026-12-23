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
import { deriveMzsScope, projectDetailKey, scopeMzsKey } from "../../api/keys";
import {
  acceptProjectColorFallback,
  acceptTrustedProjectColor,
  applyProjectPatchCaches,
  getProjectColorState,
  projectColorStateKey,
} from "../../api/projectColorState";
import { useErrorMessage } from "../../components/StateViews";
import { useI18n } from "../../i18n";
import { navigationPriority, useNavigationGuard } from "../../routes/navigation";
import type { ProjectNativeFields } from "../../types";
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

const readNativeError = (response: unknown) => {
  const record = response && typeof response === "object" ? (response as Record<string, unknown>) : undefined;
  const meta = record?.$meta as { status?: unknown } | undefined;
  const nested = record?.response as { code?: unknown; detail?: unknown; message?: unknown } | undefined;
  const rawStatus = record?.status ?? meta?.status;
  const status = typeof rawStatus === "number" ? rawStatus : Number(rawStatus ?? 0);
  return new MzsApiError({
    status: Number.isFinite(status) ? status : 0,
    code: String(nested?.code ?? record?.code ?? ""),
    message: String(nested?.detail ?? nested?.message ?? record?.error ?? ""),
  });
};

const isConflictError = (error: unknown) => {
  if (!error || typeof error !== "object") return false;
  const candidate = error as { status?: unknown; code?: unknown };
  return candidate.status === 409 || candidate.code === "VERSION_CONFLICT";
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
  const scope = deriveMzsScope(access.data);
  const detailKey = projectDetailKey(projectId, scope);
  const colorStateKey = projectColorStateKey(projectId, scope);
  const colorRequestState = getProjectColorState(queryClient, colorStateKey);
  const detailRounds = useRef(new Map<string, number>());
  const detailQuery = useProject(projectId, {
    enabled: allowed,
    onQueryStart: (requestId) => {
      const round = ++colorRequestState.nextRound;
      colorRequestState.activeDetailRound = round;
      colorRequestState.detailStatus = "pending";
      colorRequestState.failedDetailRound = null;
      detailRounds.current.set(`${colorStateKey}:${requestId}`, round);
    },
    onQuerySuccess: (requestId, data) => {
      const requestKey = `${colorStateKey}:${requestId}`;
      const round = detailRounds.current.get(requestKey);
      detailRounds.current.delete(requestKey);
      if (round === undefined || round !== colorRequestState.activeDetailRound) return;
      colorRequestState.detailStatus = "success";
      colorRequestState.failedDetailRound = null;
      colorRequestState.colorPendingConfirmation = false;
      const color = data.project.color;
      if (color !== undefined) acceptTrustedProjectColor(colorRequestState, color);
    },
    onQueryError: (requestId) => {
      const requestKey = `${colorStateKey}:${requestId}`;
      const round = detailRounds.current.get(requestKey);
      detailRounds.current.delete(requestKey);
      if (round === undefined || round !== colorRequestState.activeDetailRound) return;
      colorRequestState.detailStatus = "error";
      colorRequestState.failedDetailRound = round;
      const nativeSuccess = colorRequestState.nativeSuccess;
      if (
        nativeSuccess?.detailRound === round &&
        nativeSuccess.nativeId === colorRequestState.nextNativeId &&
        nativeSuccess.color !== undefined
      ) {
        acceptProjectColorFallback(queryClient, colorRequestState, {
          projectId,
          detailKey,
          scope,
          color: nativeSuccess.color,
        });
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
  const nativeKey = scopeMzsKey([...mzsKeys.project(projectId), "settings"], scope);
  const nativeQuery = useQuery({
    queryKey: nativeKey,
    enabled: allowed && !isMock && !!detailQuery.data,
    retry: false,
    queryFn: async ({ signal }) => {
      const nativeId = ++colorRequestState.nextNativeId;
      const detailRound = colorRequestState.activeDetailRound;
      const result = await api.callApi<ProjectNativeFields>("project", {
        params: { pk: projectId },
        suppressError: true,
      });
      if (!result?.$meta?.ok) throw readNativeError(result);
      const { label_config, sampling, show_instruction, expert_instruction, show_collab_predictions, color } = result;
      // A canceled or superseded native GET must not write any colour side effect:
      // neither nativeSuccess nor the shared detail fallback cache.
      const isCurrent = !signal?.aborted && nativeId === colorRequestState.nextNativeId;
      if (isCurrent) {
        if (!colorRequestState.nativeSuccess || nativeId >= colorRequestState.nativeSuccess.nativeId) {
          colorRequestState.nativeSuccess = {
            nativeId,
            detailRound,
            ...(color !== undefined ? { color } : {}),
          };
        }
        if (
          color !== undefined &&
          colorRequestState.detailStatus === "error" &&
          colorRequestState.failedDetailRound === detailRound
        ) {
          acceptProjectColorFallback(queryClient, colorRequestState, {
            projectId,
            detailKey,
            scope,
            color,
          });
        }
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
    // must not roll back the last trusted MZS/PATCH colour. Request status and
    // generations are used instead of millisecond timestamps.
    const detailRefreshFailed =
      colorRequestState.detailStatus === "error" && colorRequestState.failedDetailRound !== null;
    const nativeSuccess = colorRequestState.nativeSuccess;
    const nativeFallbackColor =
      detailRefreshFailed &&
      nativeSuccess?.detailRound === colorRequestState.failedDetailRound &&
      nativeSuccess.nativeId === colorRequestState.nextNativeId &&
      nativeSuccess.color !== undefined
        ? nativeSuccess.color
        : undefined;
    const trustedColor = colorRequestState.trustedColor;
    project.color =
      trustedColor !== undefined
        ? trustedColor
        : nativeFallbackColor !== undefined
          ? nativeFallbackColor
          : detailQuery.data.project.color;
    return { ...detailQuery.data, project };
  }, [
    allowed,
    detailQuery.data,
    nativeQuery.data,
    isMock,
    colorRequestState,
    colorRequestState.detailStatus,
    colorRequestState.failedDetailRound,
    colorRequestState.nativeSuccess,
    colorRequestState.trustedColor,
    colorRequestState.revision,
    colorRequestState.nextNativeId,
  ]);

  const refreshProject = () => {
    // Background refreshes must not block save completion or save-and-continue.
    // Successful PATCH caches are committed before this fire-and-forget refresh.
    void invalidateProject(queryClient, projectId, scope).catch(() => undefined);
    void queryClient.invalidateQueries({ queryKey: nativeKey, exact: true }).catch(() => undefined);
  };

  const saveProject = async (patch: Record<string, unknown>) => {
    if (!detail) return false;
    const colorState = getProjectColorState(queryClient, colorStateKey);
    if (isMock) {
      try {
        await updateProject.mutateAsync({
          id: projectId,
          version: detail.project.version,
          patch,
          colorStateKey,
          detailKey,
          scope,
          nativeKey,
        });
      } catch (error) {
        if (isConflictError(error)) refreshProject();
        throw error;
      }
    } else {
      let result;
      try {
        result = await api.callApi("updateProject", {
          params: { pk: projectId },
          body: patch,
          suppressError: true,
        });
      } catch (error) {
        if (isConflictError(error)) refreshProject();
        throw error;
      }
      if (!result?.$meta?.ok) {
        const error = readNativeError(result);
        if (isConflictError(error)) refreshProject();
        throw error;
      }
      // Native ProjectSerializer does not return version: preserve the MZS detail
      // version. Commit the completed PATCH colour and mark it pending confirmation;
      // the follow-up reads (not the local revision counter) decide the final colour.
      applyProjectPatchCaches(queryClient, colorState, {
        projectId,
        detailKey,
        scope,
        nativeKey,
        patch,
      });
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
    colorPendingConfirmation: colorRequestState.colorPendingConfirmation,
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
