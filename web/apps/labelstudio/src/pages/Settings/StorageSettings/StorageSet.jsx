import { StorageProviderForm } from "@humansignal/app-common/blocks/StorageProviderForm";
import { Button, ConfirmDialog, Spinner } from "@humansignal/ui";
import { useAtomValue } from "jotai";
import { useState, forwardRef, useCallback, useContext, useImperativeHandle } from "react";
import { Columns } from "../../../components";
import { ApiContext } from "../../../providers/ApiProvider";
import { projectAtom } from "../../../providers/ProjectProvider";
import { useSettingsCopy } from "../settingsCopy";
import { useStorageProviders } from "./providers";
import { StorageCard } from "./StorageCard";

export const StorageSet = forwardRef(
  (
    {
      title,
      target,
      rootClass,
      buttonLabel,
      // Props from parent for lifted state
      storageTypes,
      storages,
      storagesLoaded,
      loading,
      loaded,
      fetchStorages,
    },
    ref,
  ) => {
    const [pendingConfirm, setPendingConfirm] = useState(null);
    const api = useContext(ApiContext);
    const project = useAtomValue(projectAtom);

    const [storageDialog, setStorageDialog] = useState(null);
    const closeStorageDialog = () => setStorageDialog(null);

    const copy = useSettingsCopy();
    const providers = useStorageProviders();
    const isTarget = target === "export";
    const showStorageFormModal = useCallback((storage) => setStorageDialog({ storage }), []);
    const dialogTitle = storageDialog?.storage
      ? isTarget
        ? copy("Edit Target Storage", "编辑目标存储")
        : copy("Edit Source Storage", "编辑源存储")
      : isTarget
        ? copy("Connect Target Storage", "连接目标存储")
        : copy("Connect Source Storage", "连接源存储");

    const onEditStorage = useCallback(
      async (storage) => {
        showStorageFormModal(storage);
      },
      [showStorageFormModal],
    );

    // Expose showStorageFormModal to parent via ref
    useImperativeHandle(
      ref,
      () => ({
        openAddModal: () => showStorageFormModal(),
      }),
      [showStorageFormModal],
    );

    const onDeleteStorage = useCallback(
      async (storage) => {
        setPendingConfirm({
          title: copy("Deleting storage", "删除存储"),
          children: copy("This action cannot be undone. Are you sure?", "此操作无法撤销。确定继续吗？"),
          buttonLook: "negative",
          onOk: async () => {
            const response = await api.callApi("deleteStorage", {
              params: {
                type: storage.type,
                pk: storage.id,
                target,
              },
            });

            if (response !== null) fetchStorages();
          },
        });
      },
      [fetchStorages, api, target, copy],
    );

    return (
      <Columns.Column title={title}>
        <div className={rootClass.elem("controls").toClassName()}>
          <Button
            onClick={() => showStorageFormModal()}
            disabled={loading}
            look="outlined"
            data-testid={`add-${target === "export" ? "target" : "source"}-storage-button`}
            aria-label={buttonLabel}
          >
            {buttonLabel}
          </Button>
        </div>

        {loading && !loaded ? (
          <div className={rootClass.elem("empty").toClassName()}>
            <Spinner />
          </div>
        ) : storagesLoaded && storages.length === 0 ? null : (
          storages?.map?.((storage) => (
            <StorageCard
              key={storage.id}
              storage={storage}
              target={target}
              rootClass={rootClass}
              storageTypes={storageTypes}
              providerTitle={providers[storage.type]?.title.replace(/\n/g, " ")}
              onEditStorage={onEditStorage}
              onDeleteStorage={onDeleteStorage}
            />
          ))
        )}
        {storageDialog && (
          <StorageProviderForm
            dataTestId="storage-form-modal"
            title={dialogTitle}
            target={target}
            storage={storageDialog.storage}
            project={project.id}
            rootClass={rootClass}
            storageTypes={storageTypes}
            providers={providers}
            onClose={closeStorageDialog}
            onSubmit={async () => {
              closeStorageDialog();
              fetchStorages();
            }}
          />
        )}
        <ConfirmDialog
          {...pendingConfirm}
          open={pendingConfirm !== null}
          onOpenChange={(open) => {
            if (!open) setPendingConfirm(null);
          }}
        />
      </Columns.Column>
    );
  },
);
