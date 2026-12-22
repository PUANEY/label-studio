import { Link } from "react-router-dom";
import { useOverview, usePermissions } from "../../api/hooks";
import { ProgressBar, ProgressCell, StatusBadge } from "../../components/ProjectBits";
import { ProjectColorDot } from "../../components/ProjectColor/ProjectColorPicker";
import { ErrorState, LoadingState, NoPermissionState } from "../../components/StateViews";
import { TrendChart } from "../../components/TrendChart";
import { formatBytes, formatNumber, useI18n } from "../../i18n";
import { mzsRoutes } from "../../routes";
import type { ProjectSummary } from "../../types";
import { DataTable, EmptyState, PageHeader } from "../../ui";
import { Button, Card, PlusOutlined, Statistic, Typography, type TableColumnsType } from "../../ui/antd";
import layout from "../../ui/layout.module.css";
import styles from "./overview.module.css";

export const OverviewPage = ({ onCreateProject }: { onCreateProject: () => void }) => {
  const { t } = useI18n();
  const { has, isLoading: accessLoading } = usePermissions();
  const canView = has("dashboard.view");
  const { data, isLoading, isError, error, refetch } = useOverview({ enabled: canView });

  if (accessLoading) return <LoadingState rows={6} />;
  if (!canView) return <NoPermissionState />;
  if (isLoading) return <LoadingState rows={6} />;
  if (isError || !data) return <ErrorState error={error} onRetry={refetch} />;

  const completion = data.completion_rate === null ? null : Math.round(data.completion_rate * 100);
  const { storage } = data;
  const canCreate = has("projects.create");
  const canList = has("projects.view");
  const enterLink = (project: ProjectSummary, text: string) => (
    <Link to={mzsRoutes.projectData(project.id)} data-external>
      {text}
    </Link>
  );
  const columns: TableColumnsType<ProjectSummary> = [
    {
      title: t("home.table.name"),
      dataIndex: "title",
      ellipsis: true,
      render: (title, project) => (
        <div className="flex items-center gap-2 min-w-0">
          <ProjectColorDot color={project.color} />
          {enterLink(project, title)}
        </div>
      ),
    },
    { title: t("home.table.total"), dataIndex: "total", width: 88, render: formatNumber },
    {
      title: t("home.table.progress"),
      key: "progress",
      width: 145,
      render: (_, project) => <ProgressCell {...project} />,
    },
    {
      title: t("home.table.status"),
      key: "status",
      width: 90,
      render: (_, project) => <StatusBadge status={project.status} />,
    },
    {
      title: t("home.table.actions"),
      key: "actions",
      width: 115,
      render: (_, project) => (
        <Link to={mzsRoutes.projectData(project.id)} data-external data-testid={`mzs-enter-data-${project.id}`}>
          {t("home.enterData")}
        </Link>
      ),
    },
  ];

  return (
    <div className={layout.pageStack} data-testid="mzs-overview">
      <PageHeader
        title={t("home.title")}
        actions={
          <>
            {canList && <Button href={mzsRoutes.projects()}>{t("home.viewAllProjects")}</Button>}
            {canCreate && (
              <Button type="primary" icon={<PlusOutlined />} onClick={onCreateProject} data-testid="mzs-create-project">
                {t("home.createProject")}
              </Button>
            )}
          </>
        }
      />
      <div className={styles.stats}>
        <Card>
          <Statistic title={t("home.card.projects")} value={formatNumber(data.project_count)} />
          <Typography.Text type="secondary">
            {t("home.card.projectsActive", { n: formatNumber(data.active_project_count) })}
          </Typography.Text>
        </Card>
        <Card>
          <Statistic title={t("home.card.tasks")} value={formatNumber(data.task_count)} />
          <Typography.Text type="secondary">
            {t("home.card.tasksFinished", { n: formatNumber(data.finished_task_count) })}
          </Typography.Text>
        </Card>
        <Card>
          <Statistic title={t("home.card.completion")} value={completion === null ? "—" : `${completion}%`} />
          {completion === null ? (
            <Typography.Text type="secondary">{t("home.card.completionEmpty")}</Typography.Text>
          ) : (
            <ProgressBar value={completion} />
          )}
        </Card>
        <Card>
          <Statistic
            title={t("home.card.storage")}
            value={storage.bytes === null ? t("home.card.storageUnknown") : formatBytes(storage.bytes)}
          />
          <Typography.Text type="secondary">
            {[
              storage.file_count === null ? null : t("home.card.storageFiles", { n: formatNumber(storage.file_count) }),
              t(`home.storage.${storage.coverage}`),
            ]
              .filter(Boolean)
              .join(" · ")}
          </Typography.Text>
        </Card>
      </div>
      <div className={styles.panels}>
        <Card
          title={<h2>{t("home.recent")}</h2>}
          extra={
            canList && (
              <Link to={mzsRoutes.projects()} data-external>
                {t("home.viewAll")}
              </Link>
            )
          }
        >
          <div data-testid="mzs-recent-projects">
            <DataTable
              rowKey="id"
              dataSource={data.recent_projects}
              columns={columns}
              scroll={{ x: 560 }}
              locale={{
                emptyText: (
                  <EmptyState
                    description={
                      <>
                        <strong>{t("home.empty.title")}</strong>
                        <div>{t("home.empty.description")}</div>
                      </>
                    }
                    action={canCreate && <Button onClick={onCreateProject}>{t("home.createProject")}</Button>}
                  />
                ),
              }}
            />
          </div>
        </Card>
        <Card title={<h2>{t("home.trend")}</h2>}>
          <TrendChart points={data.trend} />
        </Card>
      </div>
    </div>
  );
};
