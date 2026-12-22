import { Button, EmptyState, Spinner, Tooltip, Typography, Card } from "@humansignal/ui";
import {
  AppCloudCustomIcon,
  IconCloudProviderAzure,
  IconCloudProviderGCS,
  IconCloudProviderRedis,
  IconCloudProviderS3,
  IconExternal,
} from "@humansignal/icons";
import { useEffect, useRef } from "react";
import { useHistory, useLocation } from "react-router-dom";
import { useUpdatePageTitle, createTitleFromSegments } from "@humansignal/core";
import { useProject } from "../../../providers/ProjectProvider";
import { cn } from "../../../utils/bem";
import { StorageSet } from "./StorageSet";
import { useStorageCard } from "./hooks/useStorageCard";
import { useSettingsCopy } from "../settingsCopy";
import "./StorageSettings.prefix.css";

export const StorageSettings = () => {
  const { project } = useProject();
  const rootClass = cn("storage-settings"); // TODO: Remove in the next BEM cleanup
  const history = useHistory();
  const location = useLocation();
  const sourceStorageRef = useRef();
  const targetStorageRef = useRef();

  const copy = useSettingsCopy();
  const heading = copy("Cloud Storage", "云存储");
  const description = copy(
    "Use cloud or database storage as the source for your labeling tasks or the target of your completed annotations.",
    "使用云存储或数据库存储作为标注任务的数据源，或作为已完成标注的保存目标。",
  );
  const addSource = copy("Add Source Storage", "添加源存储");
  const addTarget = copy("Add Target Storage", "添加目标存储");
  useUpdatePageTitle(createTitleFromSegments([project?.title, copy("Cloud Storage Settings", "云存储设置")]));

  // Fetch storage data at parent level
  const sourceStorage = useStorageCard("", project?.id);
  const targetStorage = useStorageCard("export", project?.id);

  // Check if any storages exist
  const hasAnyStorages = sourceStorage.storages?.length > 0 || targetStorage.storages?.length > 0;
  const isLoading = sourceStorage.loading || targetStorage.loading;
  const isLoaded = sourceStorage.loaded && targetStorage.loaded;

  // Handle auto-open query parameter
  useEffect(() => {
    const urlParams = new URLSearchParams(location.search);
    if (urlParams.get("open") !== "source" || !isLoaded || !sourceStorageRef.current) return;
    sourceStorageRef.current.openAddModal();
    urlParams.delete("open");
    history.replace({ ...location, search: urlParams.toString() });
  }, [location, history, isLoaded]);

  return (
    <section className="max-w-[680px] flex flex-col min-h-full">
      <Typography variant="headline" size="medium" className="mb-base">
        {heading}
      </Typography>
      {hasAnyStorages && (
        <Typography size="small" className="text-neutral-content-subtler mb-wider">
          {description}
        </Typography>
      )}

      {isLoading && !isLoaded && <Spinner size="large" fill />}

      {/* Always render StorageSet components (hidden when showing EmptyState) so refs are populated */}
      <div className={!hasAnyStorages && isLoaded ? "hidden" : ""}>
        <div className="grid grid-cols-2 gap-wider">
          <StorageSet
            ref={sourceStorageRef}
            title={copy("Source Cloud Storage", "源云存储")}
            buttonLabel={addSource}
            rootClass={rootClass}
            storageTypes={sourceStorage.storageTypes}
            storages={sourceStorage.storages}
            storagesLoaded={sourceStorage.storagesLoaded}
            loading={sourceStorage.loading}
            loaded={sourceStorage.loaded}
            fetchStorages={sourceStorage.fetchStorages}
          />

          <StorageSet
            ref={targetStorageRef}
            title={copy("Target Cloud Storage", "目标云存储")}
            target="export"
            buttonLabel={addTarget}
            rootClass={rootClass}
            storageTypes={targetStorage.storageTypes}
            storages={targetStorage.storages}
            storagesLoaded={targetStorage.storagesLoaded}
            loading={targetStorage.loading}
            loaded={targetStorage.loaded}
            fetchStorages={targetStorage.fetchStorages}
          />
        </div>
      </div>

      {/* Show EmptyState when no storages exist */}
      {!hasAnyStorages && isLoaded && !isLoading && (
        <Card size="compact" title="" className="bg-primary-background border-primary-border-subtler p-base">
          <EmptyState
            size="medium"
            variant="primary"
            icon={<AppCloudCustomIcon />}
            title={copy("Add your first cloud storage", "添加第一个云存储")}
            description={description}
            additionalContent={
              <div className="flex items-center justify-center gap-base" data-testid="dm-storage-provider-icons">
                <Tooltip title="Amazon S3">
                  <div className="flex items-center justify-center p-tight" aria-label="Amazon S3">
                    <IconCloudProviderS3 width={32} height={32} className="text-neutral-content-subtler" />
                  </div>
                </Tooltip>
                <Tooltip title="Google Cloud Storage">
                  <div className="flex items-center justify-center p-tight" aria-label="Google Cloud Storage">
                    <IconCloudProviderGCS width={32} height={32} className="text-neutral-content-subtler" />
                  </div>
                </Tooltip>
                <Tooltip title="Azure Blob Storage">
                  <div className="flex items-center justify-center p-tight" aria-label="Azure Blob Storage">
                    <IconCloudProviderAzure width={32} height={32} className="text-neutral-content-subtler" />
                  </div>
                </Tooltip>
                <Tooltip title={copy("Redis Storage", "Redis 存储")}>
                  <div
                    className="flex items-center justify-center p-tight"
                    aria-label={copy("Redis Storage", "Redis 存储")}
                  >
                    <IconCloudProviderRedis width={32} height={32} className="text-neutral-content-subtler" />
                  </div>
                </Tooltip>
              </div>
            }
            actions={
              <div className="flex gap-base">
                <Button
                  data-testid="add-source-storage-button-empty-state"
                  aria-label={addSource}
                  onClick={() => sourceStorageRef.current?.openAddModal()}
                >
                  {addSource}
                </Button>
                <Button
                  data-testid="add-target-storage-button-empty-state"
                  aria-label={addTarget}
                  onClick={() => targetStorageRef.current?.openAddModal()}
                >
                  {addTarget}
                </Button>
              </div>
            }
            footer={
              !window.APP_SETTINGS?.whitelabel_is_active && (
                <Typography variant="label" size="small" className="text-primary-link">
                  <a
                    href="https://docs.humansignal.com/guide/storage"
                    target="_blank"
                    rel="noopener noreferrer"
                    data-testid="storage-help-link"
                    aria-label={copy(
                      "Learn more about cloud storage (opens in new window)",
                      "了解云存储（在新窗口打开）",
                    )}
                    className="inline-flex items-center gap-tighter hover:underline"
                  >
                    {copy("Learn more", "了解更多")}
                    <IconExternal width={16} height={16} />
                  </a>
                </Typography>
              )
            }
          />
        </Card>
      )}
    </section>
  );
};

StorageSettings.title = "Cloud Storage";
StorageSettings.path = "/storage";
