import { useI18n } from "../../../i18n";
import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import {
  ConfirmDialog,
  type ConfirmDialogContent,
  Badge,
  Button,
  cnm,
  Message,
  ToastType,
  Typography,
  useToast,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@humansignal/ui";
import { useLocation } from "react-router-dom";
import { LeaveBlocker, type LeaveBlockerCallbacks } from "apps/labelstudio/src/components/LeaveBlocker/LeaveBlocker";
import { Skeleton } from "@humansignal/ui";

import { HotkeySection } from "./Hotkeys/Section";
import { ImportDialog } from "./Hotkeys/Import";
import { KeyboardKey } from "./Hotkeys/Key";
import { useHotkeyTranslations } from "./Hotkeys/i18n";
import {
  type Hotkey,
  type Section,
  type DirtyState,
  type DuplicateConfirmDialog,
  type ImportData,
  clearDynamicHotkeySections,
  getHotkeySections,
  subscribeDynamicHotkeys,
} from "./Hotkeys/utils";
import styles from "../AccountSettings.module.css";
import { getSaveSuccessMessage, type HotkeyScope, useHotkeys } from "../hooks/useHotkeys";
import {
  parseProjectHotkeyScopeFromSearch,
  ProjectHotkeyScopeSelector,
  type ProjectHotkeyScopeResolution,
} from "../components/ProjectHotkeyScopeSelector";

export const useHotkeySections = (scope?: HotkeyScope | null): Section[] => {
  const includeDynamic = scope?.kind === "project";
  return useSyncExternalStore(
    subscribeDynamicHotkeys,
    () => getHotkeySections({ includeDynamic }),
    () => getHotkeySections({ includeDynamic }),
  );
};

export const HotkeysManager = () => {
  const { t } = useI18n();
  const [pendingConfirm, setPendingConfirm] = useState<ConfirmDialogContent | null>(null);
  const location = useLocation();
  const [isDirty, setIsDirty] = useState(false);
  const [resolution, setResolution] = useState<ProjectHotkeyScopeResolution>(() =>
    parseProjectHotkeyScopeFromSearch(location.search),
  );

  const handleResolutionChange = useCallback((nextResolution: ProjectHotkeyScopeResolution) => {
    if (nextResolution.status === "account") {
      clearDynamicHotkeySections();
    }
    setResolution(nextResolution);
  }, []);

  const handleDirtyNavigation = useCallback(({ continueCallback, cancelCallback }: LeaveBlockerCallbacks) => {
    setPendingConfirm({
      title: t("account.discard_title"),
      children: t("account.discard_body"),
      okText: t("account.discard"),
      buttonLook: "negative",
      onOk: () => {
        setIsDirty(false);
        continueCallback?.();
      },
      onCancel: cancelCallback,
    });
  }, []);

  const scope: HotkeyScope | null =
    resolution.status === "account"
      ? { kind: "account" }
      : resolution.status === "project"
        ? { kind: "project", projectId: resolution.projectId }
        : null;

  return (
    <Card className="w-full">
      <CardHeader>
        <div className="flex flex-col gap-tight">
          <CardTitle>
            <div className="flex items-center gap-tight">
              <span>{t("account.hotkeys")}</span>
              <Badge variant="beta" look="solid" shape="rounded">
                {t("account.hotkeys_beta")}
              </Badge>
            </div>
          </CardTitle>
          <CardDescription>{t("account.hotkeys_description")}</CardDescription>
        </div>
      </CardHeader>
      <CardContent>
        <div id="hotkeys-manager" className="flex flex-col gap-wide">
          <LeaveBlocker key={location.search} active={isDirty} onBlock={handleDirtyNavigation} />
          <ProjectHotkeyScopeSelector onResolutionChange={handleResolutionChange} />
          {resolution.status === "project" && (
            <div className="flex flex-col gap-tighter">
              <Typography variant="headline" size="small">
                {t("account.project_override", { project: resolution.projectTitle })}
              </Typography>
              <Typography variant="body" className="text-neutral-content-subtle">
                {t("account.project_override_hint")}
              </Typography>
            </div>
          )}
          {scope && (
            <ScopedHotkeysContent
              key={scope.kind === "project" ? `project:${scope.projectId}` : "account"}
              scope={scope}
              onDirtyChange={setIsDirty}
            />
          )}
        </div>
      </CardContent>
      <ConfirmDialog
        {...pendingConfirm}
        open={pendingConfirm !== null}
        onOpenChange={(open) => {
          if (!open) setPendingConfirm(null);
        }}
      />
    </Card>
  );
};

interface PropsScopedHotkeysContent {
  scope: HotkeyScope;
  onDirtyChange: (isDirty: boolean) => void;
}

const ScopedHotkeysContent = ({ scope, onDirtyChange }: PropsScopedHotkeysContent) => {
  const { t } = useI18n();
  const { translateSection, translateUi } = useHotkeyTranslations();
  const typedHotkeySections = useHotkeySections(scope);
  const toast = useToast();
  const [importDialogOpen, setImportDialogOpen] = useState(false);
  const [editingHotkeyId, setEditingHotkeyId] = useState<string | null>(null);
  const [dirtyState, setDirtyState] = useState<DirtyState>({});
  const [duplicateConfirmDialog, setDuplicateConfirmDialog] = useState<DuplicateConfirmDialog>({
    open: false,
    hotkeyId: null,
    newKey: null,
    conflictingHotkeys: [],
  });

  const {
    resetConfirm,
    closeResetConfirm,
    hotkeys,
    setHotkeys,
    isLoading,
    setIsLoading,
    saveHotkeysToAPI,
    handleResetToDefaults,
    handleExportHotkeys,
    handleImportHotkeys,
    hasProjectAccessError,
    isReadOnly,
  } = useHotkeys(scope);

  useEffect(() => {
    onDirtyChange(Object.values(dirtyState).some(Boolean));
  }, [dirtyState, onDirtyChange]);

  const handleScopedReset = useCallback(() => {
    if (isReadOnly) return;
    handleResetToDefaults(() => setDirtyState({}));
  }, [handleResetToDefaults, isReadOnly]);

  const handleScopedImport = useCallback(
    async (data: ImportData | Hotkey[]): Promise<boolean> => {
      if (isReadOnly) return false;
      return await handleImportHotkeys(data, () => setDirtyState({}));
    },
    [handleImportHotkeys, isReadOnly],
  );

  const getGlobalDuplicates = (hotkeyId: string, newKey: string): Hotkey[] => {
    return hotkeys.filter((h: Hotkey) => h.id !== hotkeyId && h.key === newKey);
  };

  const handleToggleHotkey = (hotkeyId: string) => {
    if (isReadOnly) return;

    const updatedHotkeys = hotkeys.map((hotkey: Hotkey) => {
      if (hotkey.id === hotkeyId) {
        return { ...hotkey, active: !hotkey.active };
      }
      return hotkey;
    });

    setHotkeys(updatedHotkeys);

    const hotkey = hotkeys.find((h: Hotkey) => h.id === hotkeyId);
    if (hotkey) {
      setDirtyState({
        ...dirtyState,
        [hotkey.section]: true,
      });
    }
  };

  const getSectionTitle = (sectionId: string): string => {
    const section = typedHotkeySections.find((s: Section) => s.id === sectionId);
    return section ? translateSection(section).title : sectionId;
  };

  const updateHotkeyKey = (hotkeyId: string, newKey: string) => {
    if (isReadOnly) return;

    const hotkey = hotkeys.find((h: Hotkey) => h.id === hotkeyId);
    if (!hotkey) return;

    const updatedHotkeys = hotkeys.map((h: Hotkey) => {
      if (h.id === hotkeyId) {
        return { ...h, key: newKey, mac: newKey };
      }
      return h;
    });

    setHotkeys(updatedHotkeys);
    setDirtyState({
      ...dirtyState,
      [hotkey.section]: true,
    });
    setEditingHotkeyId(null);
  };

  const handleSaveHotkey = (hotkeyId: string, newKey: string) => {
    if (isReadOnly) return;

    const hotkey = hotkeys.find((h: Hotkey) => h.id === hotkeyId);
    if (!hotkey) return;

    const conflictingHotkeys = getGlobalDuplicates(hotkeyId, newKey);
    if (conflictingHotkeys.length > 0) {
      setDuplicateConfirmDialog({
        open: true,
        hotkeyId,
        newKey,
        conflictingHotkeys,
      });
      return;
    }

    updateHotkeyKey(hotkeyId, newKey);
  };

  const handleConfirmDuplicate = () => {
    const { hotkeyId, newKey } = duplicateConfirmDialog;
    setDuplicateConfirmDialog({
      open: false,
      hotkeyId: null,
      newKey: null,
      conflictingHotkeys: [],
    });
    if (hotkeyId && newKey) {
      updateHotkeyKey(hotkeyId, newKey);
    }
  };

  const handleCancelDuplicate = () => {
    setDuplicateConfirmDialog({
      open: false,
      hotkeyId: null,
      newKey: null,
      conflictingHotkeys: [],
    });
  };

  const handleSaveSection = async (sectionId: string) => {
    if (isReadOnly) return;

    setIsLoading(true);

    try {
      const result = await saveHotkeysToAPI(hotkeys, {});

      if (result.ok) {
        const newDirtyState = { ...dirtyState };
        delete newDirtyState[sectionId];
        setDirtyState(newDirtyState);

        const sectionName = sectionId === "settings" ? t("editor.settings.modal_title") : getSectionTitle(sectionId);

        if (toast) {
          toast.show({
            message: getSaveSuccessMessage(
              sectionName ?? t("account.hotkeys"),
              scope.kind === "project" ? scope.projectId : undefined,
            ),
            type: ToastType.info,
          });
        }
      } else if (toast) {
        toast.show({
          message: translateUi("save_error", { error: result.error || translateUi("unknown_error") }),
          type: ToastType.error,
        });
      }
    } catch (error: unknown) {
      if (toast) {
        const errorMessage = error instanceof Error ? error.message : translateUi("unknown_error");
        toast.show({
          message: translateUi("save_error", { error: errorMessage }),
          type: ToastType.error,
        });
      }
    } finally {
      setIsLoading(false);
    }
  };

  const getHotkeysBySection = (sectionId: string): Hotkey[] => {
    return hotkeys.filter((hotkey: Hotkey) => hotkey.section === sectionId);
  };
  const duplicateBody = translateUi("duplicate_body", { key: "__HOTKEY__" });
  const [duplicateBodyBeforeKey, duplicateBodyAfterKey] = duplicateBody.split("__HOTKEY__");

  return (
    <div className="flex flex-col gap-wide">
      <div className={cnm(styles.flexRow, "justify-end !gap-tight")}>
        <Button
          variant="neutral"
          look="outlined"
          onClick={() => setImportDialogOpen(true)}
          disabled={isLoading || isReadOnly}
        >
          {t("account.import")}
        </Button>
        <Button variant="neutral" look="outlined" onClick={handleExportHotkeys} disabled={isLoading || isReadOnly}>
          {t("account.export")}
        </Button>
        <Button variant="negative" look="outlined" onClick={handleScopedReset} disabled={isLoading || isReadOnly}>
          {t("account.reset_defaults")}
        </Button>
      </div>

      <ImportDialog open={importDialogOpen} onOpenChange={setImportDialogOpen} onImport={handleScopedImport} />

      {hasProjectAccessError && (
        <Message variant="negative" title={t("account.project_unavailable")}>
          {t("account.project_access_lost")}
        </Message>
      )}
      <fieldset
        disabled={isReadOnly}
        aria-readonly={isReadOnly}
        className={cnm("m-0 min-w-0 border-0 p-0", isReadOnly && "pointer-events-none opacity-60")}
      >
        <div className={styles.sectionContent}>
          {isLoading && hotkeys.length === 0 ? (
            <div className="flex flex-col gap-wide divide-y divide-neutral-border">
              {[{ id: "loading" }, ...typedHotkeySections].map((section) => (
                <section key={section.id} className="flex flex-col gap-base pt-wide first:pt-0">
                  <div className="flex flex-col gap-tighter">
                    <Skeleton className="h-base w-[16rem]" />
                    <Skeleton className="h-base w-[18rem]" />
                  </div>
                  {[1, 2, 3].map((i) => (
                    <div key={i} className={`py-wide ${i < 3 ? "border-b border-border" : ""}`}>
                      <Skeleton className="h-5 w-44 mb-tight" />
                      <Skeleton className="h-base w-[16rem]" />
                    </div>
                  ))}
                </section>
              ))}
            </div>
          ) : (
            <div className="flex flex-col gap-wide divide-y divide-neutral-border">
              {typedHotkeySections.map((section: Section) => (
                <HotkeySection
                  key={section.id}
                  section={section}
                  hotkeys={getHotkeysBySection(section.id)}
                  editingHotkeyId={editingHotkeyId}
                  onSaveHotkey={handleSaveHotkey}
                  onCancelEdit={() => setEditingHotkeyId(null)}
                  onToggleHotkey={handleToggleHotkey}
                  onSaveSection={handleSaveSection}
                  hasChanges={dirtyState[section.id] || false}
                  onEditHotkey={isReadOnly ? () => undefined : setEditingHotkeyId}
                />
              ))}
            </div>
          )}
        </div>
      </fieldset>

      <ConfirmDialog
        open={duplicateConfirmDialog.open}
        onOpenChange={(open) => {
          if (!open) handleCancelDuplicate();
        }}
        title={translateUi("duplicate_title")}
        okText={translateUi("duplicate_allow")}
        onOk={handleConfirmDuplicate}
        onCancel={handleCancelDuplicate}
        allowClose
        dataTestId="hotkeys-duplicate-confirm"
      >
        <div className="flex flex-col gap-base">
          <Typography variant="body" size="medium" className="m-0 text-neutral-content">
            {duplicateBodyBeforeKey}
            <strong>{duplicateConfirmDialog.newKey}</strong>
            {duplicateBodyAfterKey}
          </Typography>
          <div className="max-h-60 overflow-y-auto">
            <div className="flex flex-col gap-base">
              {duplicateConfirmDialog.conflictingHotkeys.map((conflictHotkey: Hotkey) => (
                <div
                  key={conflictHotkey.id}
                  className="flex items-center justify-between p-base bg-neutral-surface rounded-small border border-warning-border-subtle"
                >
                  <div className="flex-1 min-w-0">
                    <div className="font-medium overflow-hidden text-ellipsis whitespace-nowrap">
                      {conflictHotkey.label}
                    </div>
                    <div className="text-small text-neutral-content-subtler">
                      {getSectionTitle(conflictHotkey.section)}
                    </div>
                  </div>
                  <div className="ml-tight flex-shrink-0">
                    <KeyboardKey>{conflictHotkey.key}</KeyboardKey>
                  </div>
                </div>
              ))}
            </div>
          </div>
          <Message variant="warning" size="small">
            {translateUi("duplicate_warning")}
          </Message>
        </div>
      </ConfirmDialog>

      <ConfirmDialog
        {...resetConfirm}
        title={scope.kind === "project" ? t("account.reset_project_title") : t("account.reset_confirm_title")}
        children={scope.kind === "project" ? t("account.reset_project_body") : t("account.reset_confirm_body")}
        okText={scope.kind === "project" ? t("account.reset_project") : t("account.reset_defaults")}
        open={resetConfirm !== null}
        onOpenChange={(open) => {
          if (!open) closeResetConfirm();
        }}
      />
    </div>
  );
};
