import { useJobs } from "../../api/hooks";
import type { JobState } from "../../types";
import { TaskCenterContent } from "./TaskCenterContent";

export const ACTIVE_STATES: JobState[] = ["queued", "running", "pausing", "paused", "canceling"];

export const useActiveJobCount = (enabled: boolean) => {
  const query = useJobs({ state: ACTIVE_STATES, page_size: 1 }, { enabled });
  return { count: enabled ? (query.data?.count ?? 0) : 0, isLoading: query.isLoading, isError: query.isError };
};

export const TaskCenterPanel = () => (
  <div className="p-4" style={{ width: 464, maxWidth: "92vw" }}>
    <TaskCenterContent compact />
  </div>
);
