import { usePermissions } from "../../api/hooks";
import { LoadingState, NoPermissionState } from "../../components/StateViews";
import { TaskCenterContent } from "../../components/TaskCenter/TaskCenterContent";
import { t } from "../../i18n";
import layout from "../../ui/layout.module.css";

export const TaskCenterPage = () => {
  const { has, isLoading } = usePermissions();
  if (isLoading) return <LoadingState />;
  if (!has("jobs.view")) return <NoPermissionState />;

  return (
    <div className={layout.pageStack} data-testid="mzs-task-center-page">
      <TaskCenterContent />
    </div>
  );
};

export const TaskCenterRoute = {
  path: "/tasks",
  title: () => t("jobs.title"),
  component: TaskCenterPage,
};
