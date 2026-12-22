const projectParam = "settingsProjectId";
const tabParam = "settingsTab";

export interface ProjectSettingsQuery {
  projectId: number;
  /** The settings UI owns the supported tab names and default. */
  tab?: string;
}

const isProjectId = (id: number) => Number.isSafeInteger(id) && id > 0;

export const readProjectSettingsQuery = (search: string): ProjectSettingsQuery | null => {
  const params = new URLSearchParams(search);
  const [rawId, ...extraIds] = params.getAll(projectParam);
  if (extraIds.length || !rawId || !/^\d+$/.test(rawId)) return null;
  const projectId = Number(rawId);
  if (!isProjectId(projectId)) return null;

  const tab = params.get(tabParam);
  return tab ? { projectId, tab } : { projectId };
};

/** Updates location.search. The caller owns push, replace, and the rest of the location. */
export const writeProjectSettingsQuery = (search: string, settings: ProjectSettingsQuery | null): string => {
  if (settings && !isProjectId(settings.projectId)) return search;

  const params = new URLSearchParams(search);
  params.delete(projectParam);
  params.delete(tabParam);
  if (settings) {
    params.set(projectParam, String(settings.projectId));
    if (settings.tab) params.set(tabParam, settings.tab);
  }

  const query = params.toString();
  return query ? `?${query}` : "";
};
