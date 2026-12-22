import { useMemo } from "react";
import { useSettingsCopy } from "../../settingsCopy";
import azureProvider from "./azure";
import azureSpiProvider from "./azure_spi";
import databricksProvider from "./databricks";
import gcsProvider from "./gcs";
import gcsWifProvider from "./gcswif";
import localFilesProvider from "./localFiles";
import redisProvider from "./redis";
import { s3Provider } from "./s3";
import s3sProvider from "./s3s";

// Order matches ProviderGrid rows at xl:grid-cols-4: AWS+Azure, then GCS variants+Redis, then rest.
export const useStorageProviders = () => {
  const copy = useSettingsCopy();
  return useMemo(
    () => ({
      s3: s3Provider(copy),
      s3s: s3sProvider(copy),
      azure: azureProvider(copy),
      azure_spi: azureSpiProvider(copy),
      gcs: gcsProvider(copy),
      gcswif: gcsWifProvider(copy),
      redis: redisProvider(copy),
      databricks: databricksProvider(copy),
      localfiles: localFilesProvider(copy),
    }),
    [copy],
  );
};
