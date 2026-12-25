import { useUpdatePageTitle } from "@humansignal/core";
import { useAuth } from "@humansignal/core/providers/AuthProvider";
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Flex,
  Form,
  Input,
  Modal,
  Result,
  Select,
  Skeleton,
  Switch,
  type TableColumnsType,
  Typography,
  notification,
} from "antd5";
import { useId, useMemo, useState } from "react";
import { MzsApiError } from "../../api/client";
import {
  useCreateSystemUser,
  useDeleteSystemUser,
  usePermissions,
  useSystemRoles,
  useSystemUsers,
  useUpdateSystemUser,
} from "../../api/hooks";
import { useErrorMessage } from "../../components/StateViews";
import { formatDateTime, useI18n } from "../../i18n";
import type { SystemUser } from "../../types";
import { DangerConfirm, DataTable, EmptyState, FilterBar, StatusTag } from "../../ui";
import { PageLayout } from "../../components/PageLayout";

const PAGE_SIZE_DEFAULT = 20;

interface UserEditor {
  original: SystemUser | null;
  email: string;
  displayName: string;
  roleIds: number[];
  enabled: boolean;
}

export const SystemUsersPage = () => {
  const { t } = useI18n();
  const title = t("system.users.title");
  useUpdatePageTitle(title);
  const [notice, noticeHolder] = notification.useNotification();
  const errorMessage = useErrorMessage();
  const { user: currentUser } = useAuth();
  const { has, isLoading: accessLoading } = usePermissions();
  const canManageUsers = has("system.users.manage");
  const canAssignRoles = canManageUsers && has("system.roles.manage");

  const [query, setQuery] = useState("");
  const [enabledFilter, setEnabledFilter] = useState("");
  const [roleFilter, setRoleFilter] = useState<number | "">("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(PAGE_SIZE_DEFAULT);
  const [form, setForm] = useState<UserEditor | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<SystemUser | null>(null);
  const fieldId = useId();

  const params = useMemo(
    () => ({
      q: query.trim() || undefined,
      enabled: enabledFilter === "" ? undefined : enabledFilter === "true",
      role_id: canAssignRoles && roleFilter !== "" ? roleFilter : undefined,
      page,
      page_size: pageSize,
    }),
    [query, enabledFilter, roleFilter, canAssignRoles, page, pageSize],
  );
  const usersQuery = useSystemUsers(params, { enabled: canManageUsers });
  const rolesQuery = useSystemRoles({ page_size: 100 }, { enabled: canAssignRoles });
  const createUser = useCreateSystemUser();
  const updateUser = useUpdateSystemUser();
  const deleteUser = useDeleteSystemUser();
  const roles = canAssignRoles ? (rolesQuery.data?.results ?? []) : [];
  const saving = createUser.isPending || updateUser.isPending;
  const listError = usersQuery.error;

  const openEditor = (user: SystemUser | null) => {
    setFormError(null);
    setForm({
      original: user ? { ...user, role_ids: [...user.role_ids] } : null,
      email: user?.email ?? "",
      displayName: user?.display_name ?? "",
      roleIds: [...(user?.role_ids ?? [])],
      enabled: user?.enabled ?? true,
    });
  };

  const submitForm = async () => {
    if (!form || !canManageUsers || saving) return;
    setFormError(null);
    const { original, roleIds, enabled } = form;
    const email = form.email.trim();
    const displayName = form.displayName.trim();
    const previousRoles = original?.role_ids ?? [];
    // The API treats the presence of role_ids as a separately authorized role assignment.
    const rolesChanged = roleIds.length !== previousRoles.length || roleIds.some((id) => !previousRoles.includes(id));
    const rolePatch = canAssignRoles && rolesChanged ? { role_ids: roleIds } : {};
    try {
      if (original) {
        await updateUser.mutateAsync({
          memberId: original.member_id,
          version: original.version,
          patch: { display_name: displayName, enabled, ...rolePatch },
        });
      } else {
        await createUser.mutateAsync({ email, display_name: displayName || undefined, enabled, ...rolePatch });
      }
      notice.success({ message: t(original ? "system.users.updated" : "system.users.created", { email }) });
      setForm(null);
    } catch (error) {
      setFormError(errorMessage(error));
    }
  };

  const toggleEnabled = async (user: SystemUser, enabled: boolean) => {
    if (!canManageUsers || updateUser.isPending) return;
    try {
      await updateUser.mutateAsync({ memberId: user.member_id, version: user.version, patch: { enabled } });
      notice.success({ message: t("system.users.updated", { email: user.email }) });
    } catch (error) {
      notice.error({ message: errorMessage(error) });
    }
  };

  const confirmDelete = async () => {
    if (!deleting || !canManageUsers || deleteUser.isPending) return;
    try {
      await deleteUser.mutateAsync({ memberId: deleting.member_id, version: deleting.version });
      notice.success({ message: t("system.users.deleted", { email: deleting.email }) });
      setDeleting(null);
    } catch (error) {
      notice.error({ message: errorMessage(error) });
    }
  };

  const columns: TableColumnsType<SystemUser> = [
    {
      title: t("system.users.column.user"),
      key: "user",
      width: 220,
      ellipsis: { showTitle: true },
      render: (_, user) => (
        <Flex vertical>
          <Typography.Text strong ellipsis>
            {user.display_name || user.email}
          </Typography.Text>
          {(currentUser?.email === user.email || (user.user_id !== undefined && currentUser?.id === user.user_id)) && (
            <Typography.Text type="secondary">{t("system.users.self")}</Typography.Text>
          )}
        </Flex>
      ),
    },
    { title: t("system.users.column.email"), dataIndex: "email", width: 250, ellipsis: { showTitle: true } },
    {
      title: t("system.users.column.roles"),
      key: "roles",
      width: 190,
      render: (_, user) =>
        user.role_ids.length ? (
          <Flex wrap="wrap" gap={4}>
            {user.role_ids.map((id) => (
              <StatusTag key={id} tone="processing">
                {roles.find((role) => role.id === id)?.name ?? String(id)}
              </StatusTag>
            ))}
          </Flex>
        ) : (
          <StatusTag>{t("system.users.unassigned")}</StatusTag>
        ),
    },
    {
      title: t("common.status"),
      key: "enabled",
      width: 100,
      render: (_, user) => (
        <Switch
          size="small"
          checked={user.enabled}
          disabled={!canManageUsers || updateUser.isPending}
          loading={updateUser.isPending && updateUser.variables?.memberId === user.member_id}
          onChange={(enabled) => toggleEnabled(user, enabled)}
          aria-label={`${user.email} ${t("system.users.field.enabled")}`}
          data-testid={`mzs-user-toggle-${user.member_id}`}
        />
      ),
    },
    {
      title: t("system.users.column.createdAt"),
      key: "created_at",
      width: 148,
      render: (_, user) => (
        <Typography.Text type="secondary">{user.created_at ? formatDateTime(user.created_at) : "—"}</Typography.Text>
      ),
    },
    {
      title: t("common.actions"),
      key: "actions",
      width: 140,
      fixed: "right",
      render: (_, user) =>
        canManageUsers && (
          <Flex gap={4}>
            <Button
              type="link"
              size="small"
              onClick={() => openEditor(user)}
              data-testid={`mzs-user-edit-${user.member_id}`}
            >
              {t("common.edit")}
            </Button>
            <Button
              type="link"
              size="small"
              danger
              onClick={() => setDeleting({ ...user })}
              data-testid={`mzs-user-delete-${user.member_id}`}
            >
              {t("common.delete")}
            </Button>
          </Flex>
        ),
    },
  ];

  if (accessLoading) {
    return (
      <div role="status" aria-label={t("common.loading")}>
        <Skeleton active paragraph={{ rows: 6 }} />
      </div>
    );
  }
  if (!canManageUsers || (listError instanceof MzsApiError && listError.isForbidden)) {
    return (
      <div data-testid="mzs-no-permission">
        <Result status="403" title={t("state.forbidden.title")} subTitle={t("state.forbidden.description")} />
      </div>
    );
  }
  if (listError instanceof MzsApiError && listError.isUnauthenticated) {
    return (
      <div data-testid="mzs-unauthenticated">
        <Result
          status="warning"
          title={t("state.unauthenticated.title")}
          subTitle={t("state.unauthenticated.description")}
          extra={
            <Button href="/user/login/" data-external>
              {t("state.relogin")}
            </Button>
          }
        />
      </div>
    );
  }

  const data = usersQuery.data;
  const formTitle = t(form?.original ? "system.users.editTitle" : "system.users.createTitle");
  const saveButtonProps = { disabled: saving, "data-testid": "mzs-user-save" };

  const filters = (
    <FilterBar label={title}>
      <Input.Search
        allowClear
        value={query}
        aria-label={t("system.users.search")}
        placeholder={t("system.users.search")}
        style={{ width: "min(260px, 100%)" }}
        onChange={(event) => {
          setQuery(event.target.value);
          setPage(1);
        }}
        data-testid="mzs-user-search"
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
        aria-label={t("common.status")}
        data-testid="mzs-user-status-filter"
        style={{ minWidth: 140 }}
      />
      {canAssignRoles && (
        <Select
          value={roleFilter}
          options={[
            { value: "" as const, label: t("common.allRoles") },
            ...roles.map((role) => ({ value: role.id, label: role.name })),
          ]}
          onChange={(value) => {
            setRoleFilter(value);
            setPage(1);
          }}
          aria-label={t("system.users.column.roles")}
          data-testid="mzs-user-role-filter"
          style={{ minWidth: 140 }}
        />
      )}
    </FilterBar>
  );

  return (
    <PageLayout
      data-testid="mzs-system-page"
      title={title}
      actions={
        canManageUsers && (
          <Button type="primary" onClick={() => openEditor(null)} data-testid="mzs-user-create">
            {t("system.users.create")}
          </Button>
        )
      }
    >
      <Card>
        <Flex vertical gap={12}>
          {filters}
          {noticeHolder}
          {usersQuery.isError ? (
            <div data-testid="mzs-error-state">
              <Alert
                type="error"
                showIcon
                message={t("state.error.title")}
                description={
                  <>
                    {errorMessage(listError)}
                    <br />
                    {t("state.error.description")}
                  </>
                }
                action={<Button onClick={() => usersQuery.refetch()}>{t("common.retry")}</Button>}
              />
            </div>
          ) : (
            <div data-testid={data ? "mzs-users-table" : undefined}>
              <DataTable
                rowKey="member_id"
                dataSource={data?.results ?? []}
                columns={columns}
                loading={usersQuery.isFetching}
                scroll={{ x: 1048 }}
                locale={{
                  emptyText: usersQuery.isLoading ? null : (
                    <EmptyState
                      description={
                        <Flex vertical>
                          <Typography.Text>{t("state.empty.title")}</Typography.Text>
                          <Typography.Text type="secondary">{t("state.empty.description")}</Typography.Text>
                        </Flex>
                      }
                    />
                  ),
                }}
                pagination={{
                  current: page,
                  pageSize,
                  total: data?.count ?? 0,
                  showTotal: (total) => t("common.total", { n: total }),
                  showSizeChanger: true,
                  pageSizeOptions: [10, 20, 30, 50, 100],
                  onChange: (nextPage, nextSize) => {
                    setPage(nextSize === pageSize ? nextPage : 1);
                    setPageSize(nextSize);
                  },
                }}
              />
            </div>
          )}
        </Flex>
      </Card>

      {canManageUsers && form && (
        <Modal
          open
          title={formTitle}
          okText={t("common.save")}
          cancelText={t("common.cancel")}
          onOk={submitForm}
          onCancel={saving ? undefined : () => setForm(null)}
          confirmLoading={saving}
          okButtonProps={saveButtonProps}
          cancelButtonProps={{ disabled: saving }}
          closable={!saving}
          keyboard={!saving}
          maskClosable={false}
          width={480}
        >
          <Form layout="vertical" disabled={saving} aria-label={formTitle} data-testid="mzs-user-modal">
            <Form.Item
              label={t("system.users.field.email")}
              htmlFor={`${fieldId}-email`}
              required
              extra={!form.original && t("system.users.emailHint")}
            >
              <Input
                id={`${fieldId}-email`}
                value={form.email}
                disabled={saving || !!form.original}
                aria-required="true"
                status={formError && !form.email ? "error" : undefined}
                onChange={(event) => setForm({ ...form, email: event.target.value })}
                data-testid="mzs-user-email"
              />
            </Form.Item>
            <Form.Item label={t("system.users.field.displayName")} htmlFor={`${fieldId}-name`}>
              <Input
                id={`${fieldId}-name`}
                value={form.displayName}
                onChange={(event) => setForm({ ...form, displayName: event.target.value })}
                data-testid="mzs-user-name"
              />
            </Form.Item>
            {canAssignRoles && (
              <Form.Item label={<span id={`${fieldId}-roles`}>{t("system.users.field.roles")}</span>}>
                <Flex vertical gap={4} role="group" aria-labelledby={`${fieldId}-roles`}>
                  {roles.length === 0 ? (
                    <Typography.Text type="secondary">{t("common.none")}</Typography.Text>
                  ) : (
                    roles.map((role) => (
                      <Checkbox
                        key={role.id}
                        checked={form.roleIds.includes(role.id)}
                        onChange={(event) => {
                          const roleIds = event.target.checked
                            ? [...form.roleIds, role.id]
                            : form.roleIds.filter((id) => id !== role.id);
                          setForm({ ...form, roleIds });
                        }}
                        data-testid={`mzs-user-role-${role.key}`}
                      >
                        {role.name}
                        {role.description && (
                          <Typography.Text type="secondary" style={{ display: "block" }}>
                            {role.description}
                          </Typography.Text>
                        )}
                      </Checkbox>
                    ))
                  )}
                </Flex>
              </Form.Item>
            )}
            <Form.Item label={t("system.users.field.enabled")} htmlFor={`${fieldId}-enabled`}>
              <Switch
                id={`${fieldId}-enabled`}
                checked={form.enabled}
                onChange={(enabled) => setForm({ ...form, enabled })}
              />
            </Form.Item>
            {formError && (
              <div data-testid="mzs-user-form-error">
                <Alert type="error" showIcon message={formError} />
              </div>
            )}
          </Form>
        </Modal>
      )}

      {canManageUsers && deleting && (
        <DangerConfirm
          open
          title={t("system.users.deleteTitle")}
          confirmText={t("system.users.deleteAction")}
          cancelText={t("common.cancel")}
          loading={deleteUser.isPending}
          onConfirm={confirmDelete}
          onCancel={() => setDeleting(null)}
        >
          <span data-testid="mzs-user-delete-dialog">
            {t("system.users.deleteConfirm", { name: deleting.display_name || deleting.email })}
          </span>
        </DangerConfirm>
      )}
    </PageLayout>
  );
};
