import { useUpdatePageTitle } from "@humansignal/core";
import { useState } from "react";
import {
  Alert,
  Button,
  Card,
  Flex,
  Form,
  Input,
  Pagination,
  Select,
  Switch,
  Typography,
  notification,
  type TableColumnsType,
} from "antd5";
import {
  useCreateSystemRole,
  useDeleteSystemRole,
  usePermissions,
  useSystemRoles,
  useUpdateSystemRole,
} from "../../api/hooks";
import { ErrorState, LoadingState, NoPermissionState, useErrorMessage } from "../../components/StateViews";
import { formatDateTime, useI18n } from "../../i18n";
import type { SystemRole } from "../../types";
import { DangerConfirm, DataTable, EmptyState, FilterBar, FormModal, StatusTag } from "../../ui";
import { PageLayout } from "../../components/PageLayout";
import { RolePermissionsDrawer } from "./RolePermissionsDrawer";

type RoleFields = Pick<SystemRole, "key" | "name" | "description" | "enabled">;

export const SystemRolesPage = () => {
  const { t } = useI18n();
  const title = t("system.roles.title");
  useUpdatePageTitle(title);
  const [notice, noticeHolder] = notification.useNotification();
  const errorMessage = useErrorMessage();
  const { has, isLoading: accessLoading } = usePermissions();
  const canManage = has("system.roles.manage");

  const [query, setQuery] = useState("");
  const [enabledFilter, setEnabledFilter] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [editor, setEditor] = useState<{ role: SystemRole | null } | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<SystemRole | null>(null);
  const [assigning, setAssigning] = useState<SystemRole | null>(null);

  const rolesQuery = useSystemRoles(
    {
      q: query.trim() || undefined,
      enabled: enabledFilter === "" ? undefined : enabledFilter === "true",
      page,
      page_size: pageSize,
    },
    { enabled: canManage },
  );
  const createRole = useCreateSystemRole();
  const updateRole = useUpdateSystemRole();
  const deleteRole = useDeleteSystemRole();

  const openEditor = (role: SystemRole | null) => {
    setFormError(null);
    setEditor({ role });
  };

  const submitForm = async (values: RoleFields) => {
    if (!editor) return;
    const { role } = editor;
    const name = values.name.trim();
    const description = values.description.trim();
    setFormError(null);
    try {
      if (role) {
        await updateRole.mutateAsync({
          id: role.id,
          version: role.version,
          patch: { name, description, ...(!role.system && { enabled: values.enabled }) },
        });
      } else {
        await createRole.mutateAsync({ key: values.key.trim(), name, description, enabled: values.enabled });
      }
      notice.success({ message: t(role ? "system.roles.updated" : "system.roles.created", { name }) });
      setEditor(null);
    } catch (error) {
      setFormError(errorMessage(error));
    }
  };

  const toggleEnabled = async (role: SystemRole, enabled: boolean) => {
    if (role.system) return;
    try {
      await updateRole.mutateAsync({ id: role.id, version: role.version, patch: { enabled } });
      notice.success({ message: t("system.roles.updated", { name: role.name }) });
    } catch (error) {
      notice.error({ message: errorMessage(error), duration: 0 });
    }
  };

  const confirmDelete = async () => {
    if (!deleting || deleting.system) return;
    setDeleteError(null);
    try {
      await deleteRole.mutateAsync({ id: deleting.id, version: deleting.version });
      notice.success({ message: t("system.roles.deleted", { name: deleting.name }) });
      setDeleting(null);
    } catch (error) {
      setDeleteError(errorMessage(error));
    }
  };

  if (accessLoading) return <LoadingState rows={6} />;
  if (!canManage) return <NoPermissionState />;

  const columns: TableColumnsType<SystemRole> = [
    {
      key: "name",
      title: t("system.roles.column.name"),
      width: 190,
      render: (_, role) => (
        <Flex align="center" gap="small" wrap>
          <Typography.Text strong>{role.name}</Typography.Text>
          {role.system && <StatusTag tone="processing">{t("system.roles.builtin")}</StatusTag>}
        </Flex>
      ),
    },
    {
      key: "key",
      title: t("system.roles.column.key"),
      width: 180,
      render: (_, role) => <Typography.Text code>{role.key}</Typography.Text>,
    },
    {
      key: "description",
      title: t("system.roles.column.description"),
      dataIndex: "description",
      width: 300,
      ellipsis: { showTitle: true },
    },
    { key: "members", title: t("system.roles.column.members"), dataIndex: "member_count", width: 100 },
    {
      key: "enabled",
      title: t("common.status"),
      width: 110,
      render: (_, role) => (
        <Switch
          size="small"
          checked={role.enabled}
          disabled={role.system}
          loading={updateRole.isPending && updateRole.variables?.id === role.id}
          onChange={(enabled) => toggleEnabled(role, enabled)}
          aria-label={`${role.name} ${t("system.roles.field.enabled")}`}
          data-testid={`mzs-role-toggle-${role.key}`}
        />
      ),
    },
    {
      key: "created_at",
      title: t("system.roles.column.createdAt"),
      width: 150,
      render: (_, role) => (role.created_at ? formatDateTime(role.created_at) : "—"),
    },
    {
      key: "actions",
      title: t("common.actions"),
      width: 220,
      fixed: "right",
      render: (_, role) => (
        <Flex wrap>
          <Button
            type="link"
            size="small"
            disabled={role.key === "admin"}
            onClick={() => setAssigning(role)}
            data-testid={`mzs-role-assign-${role.key}`}
          >
            {t("system.roles.assign")}
          </Button>
          <Button type="link" size="small" onClick={() => openEditor(role)} data-testid={`mzs-role-edit-${role.key}`}>
            {t("common.edit")}
          </Button>
          <Button
            type="link"
            size="small"
            danger
            disabled={role.system}
            onClick={() => {
              setDeleteError(null);
              setDeleting(role);
            }}
            data-testid={`mzs-role-delete-${role.key}`}
          >
            {t("common.delete")}
          </Button>
        </Flex>
      ),
    },
  ];

  const data = rolesQuery.data;
  const editing = editor?.role;
  const required = [{ required: true, whitespace: true, message: t("common.required") }];

  const filters = (
    <FilterBar label={title}>
      <Input.Search
        allowClear
        value={query}
        placeholder={t("system.roles.search")}
        style={{ width: "min(260px, 100%)" }}
        aria-label={t("system.roles.search")}
        onChange={(event) => {
          setQuery(event.target.value);
          setPage(1);
        }}
        data-testid="mzs-role-search"
      />
      <Select
        value={enabledFilter}
        options={[
          { value: "", label: t("common.allStatus") },
          { value: "true", label: t("common.enabled") },
          { value: "false", label: t("common.disabled") },
        ]}
        onChange={(value) => {
          setEnabledFilter(value);
          setPage(1);
        }}
        data-testid="mzs-role-status-filter"
        aria-label={t("common.status")}
      />
    </FilterBar>
  );

  return (
    <PageLayout
      data-testid="mzs-system-page"
      title={title}
      actions={
        <Button type="primary" onClick={() => openEditor(null)} data-testid="mzs-role-create">
          {t("system.roles.create")}
        </Button>
      }
    >
      {noticeHolder}
      <Card>
        <Flex vertical gap="middle">
          {filters}
          {rolesQuery.isLoading ? (
            <LoadingState rows={5} />
          ) : rolesQuery.isError ? (
            <ErrorState error={rolesQuery.error} onRetry={() => rolesQuery.refetch()} />
          ) : (
            <DataTable
              dataSource={data?.results ?? []}
              columns={columns}
              scroll={{ x: 1250 }}
              rowKey="id"
              locale={{ emptyText: <EmptyState description={t("state.empty.title")} /> }}
              data-testid="mzs-roles-table"
            />
          )}
          {data && (
            <Pagination
              align="end"
              current={page}
              pageSize={pageSize}
              total={data.count}
              showTotal={(n) => t("common.total", { n })}
              showSizeChanger
              pageSizeOptions={[10, 20, 30, 50, 100]}
              onChange={(nextPage, nextSize) => {
                setPage(nextSize === pageSize ? nextPage : 1);
                setPageSize(nextSize);
              }}
              data-testid="mzs-table-footer"
            />
          )}
        </Flex>
      </Card>

      {editor && (
        <FormModal<RoleFields>
          open
          title={t(editing ? "system.roles.editTitle" : "system.roles.createTitle")}
          onCancel={() => setEditor(null)}
          onSubmit={submitForm}
          loading={createRole.isPending || updateRole.isPending}
          okText={t("common.save")}
          cancelText={t("common.cancel")}
          formProps={{ initialValues: editing ?? { key: "", name: "", description: "", enabled: true } }}
        >
          <div data-testid="mzs-role-modal">
            <Form.Item
              name="key"
              label={t("system.roles.field.key")}
              rules={required}
              extra={t("system.roles.keyHint")}
            >
              <Input disabled={Boolean(editing)} data-testid="mzs-role-key" />
            </Form.Item>
            <Form.Item name="name" label={t("system.roles.field.name")} rules={required}>
              <Input data-testid="mzs-role-name" />
            </Form.Item>
            <Form.Item name="description" label={t("system.roles.field.description")}>
              <Input.TextArea rows={3} data-testid="mzs-role-description" />
            </Form.Item>
            <Form.Item name="enabled" label={t("system.roles.field.enabled")} valuePropName="checked">
              <Switch disabled={editing?.system} />
            </Form.Item>
            {formError && <Alert type="error" showIcon message={formError} data-testid="mzs-role-form-error" />}
          </div>
        </FormModal>
      )}

      <DangerConfirm
        open={deleting !== null}
        title={t("system.roles.deleteTitle")}
        confirmText={t("common.delete")}
        cancelText={t("common.cancel")}
        loading={deleteRole.isPending}
        onConfirm={confirmDelete}
        onCancel={() => setDeleting(null)}
      >
        <Flex vertical gap="small" data-testid="mzs-role-delete-dialog">
          {deleting && t("system.roles.deleteConfirm", { name: deleting.name })}
          {deleteError && <Alert type="error" showIcon message={deleteError} />}
        </Flex>
      </DangerConfirm>

      <RolePermissionsDrawer
        role={assigning}
        open={assigning !== null}
        onOpenChange={(open) => {
          if (!open) setAssigning(null);
        }}
      />
    </PageLayout>
  );
};
