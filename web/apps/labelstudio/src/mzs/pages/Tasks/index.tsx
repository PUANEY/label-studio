import { usePermissions } from "../../api/hooks";
import { LoadingState, NoPermissionState } from "../../components/StateViews";
import { TaskCenterPanel } from "../../components/TaskCenter/TaskCenterPanel";
import { t } from "../../i18n";

export const TaskCenterPage = () => {
  const { has, isLoading } = usePermissions();
  if (isLoading) return <LoadingState />;
  if (!has("jobs.view")) return <NoPermissionState />;

  return (
    <div className="px-4 py-4" data-testid="mzs-task-center-page">
      <TaskCenterPanel />
    </div>
  );
};

export const TaskCenterRoute = {
  path: "/tasks",
  title: () => t("jobs.title"),
  component: TaskCenterPage,
};
