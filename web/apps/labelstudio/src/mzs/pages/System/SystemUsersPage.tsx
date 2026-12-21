/**
 * 系统管理 / 用户管理（对照截图 10）。
 * 列表按 q / enabled / role_id 服务端筛选分页；创建与邀请复用原生用户流程，删除是撤销组织成员。
 */

import { useMemo, useState } from "react";
import {
  Badge,
  Button,
  Checkbox,
  ConfirmDialog,
  Input,
  ModalWindow,
  SearchInput,
  Select,
  Toggle,
  useToast,
  ToastType,
  DataTable,
  type ExtendedDataTableColumnDef,
} from "@humansignal/ui";
import { useAuth } from "@humansignal/core/providers/AuthProvider";
import {
  useCreateSystemUser,
  useDeleteSystemUser,
  usePermissions,
  useSystemRoles,
  useSystemUsers,
  useUpdateSystemUser,
} from "../../api/hooks";
import { ErrorState, LoadingState, NoPermissionState, useErrorMessage } from "../../components/StateViews";
import { formatDateTime, useI18n } from "../../i18n";
import type { SystemUser } from "../../types";
import { RowAction, SystemPageLayout, TableFooter } from "./shared";

const PAGE_SIZE_DEFAULT = 20;

interface UserFormState {
  memberId: number | null;
  email: string;
  displayName: string;
  roleIds: number[];
  enabled: boolean;
  version: number;
}

const emptyForm = (): UserFormState => ({
  memberId: null,
  email: "",
  displayName: "",
  roleIds: [],
  enabled: true,
  version: 1,
});

export const SystemUsersPage = () => {
  const { t } = useI18n();
  const toast = useToast();
  const errorMessage = useErrorMessage();
  const { user: currentUser } = useAuth();
  const { has, isLoading: accessLoading } = usePermissions();
  const canManage = has("system.users.manage");

  const [query, setQuery] = useState("");
  const [enabledFilter, setEnabledFilter] = useState<string>("");
  const [roleFilter, setRoleFilter] = useState<number | "">("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(PAGE_SIZE_DEFAULT);

  const [form, setForm] = useState<UserFormState | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<SystemUser | null>(null);

  const params = useMemo(
    () => ({
      q: query.trim() || undefined,
      enabled: enabledFilter === "" ? undefined : enabledFilter === "true",
      role_id: roleFilter === "" ? undefined : roleFilter,
      page,
      page_size: pageSize,
    }),
    [query, enabledFilter, roleFilter, page, pageSize],
  );

  const usersQuery = useSystemUsers(params, { enabled: canManage });
  const rolesQuery = useSystemRoles({ page_size: 100 }, { enabled: canManage });
  const createUser = useCreateSystemUser();
  const updateUser = useUpdateSystemUser();
  const deleteUser = useDeleteSystemUser();

  const roles = rolesQuery.data?.results ?? [];
  const roleName = (id: number) => roles.find((role) => role.id === id)?.name ?? String(id);

  const openCreate = () => {
    setFormError(null);
    setForm(emptyForm());
  };

  const openEdit = (user: SystemUser) => {
    setFormError(null);
    setForm({
      memberId: user.member_id,
      email: user.email,
      displayName: user.display_name,
      roleIds: [...user.role_ids],
      enabled: user.enabled,
      version: user.version,
    });
  };

  const submitForm = async () => {
    if (!form) return;
    setFormError(null);
    try {
      if (form.memberId === null) {
        await createUser.mutateAsync({
          email: form.email.trim(),
          display_name: form.displayName.trim() || undefined,
          enabled: form.enabled,
          role_ids: form.roleIds,
        });
        toast?.show({ message: t("system.users.created", { email: form.email.trim() }), type: ToastType.info });
      } else {
        await updateUser.mutateAsync({
          memberId: form.memberId,
          version: form.version,
          patch: { display_name: form.displayName.trim(), enabled: form.enabled, role_ids: form.roleIds },
        });
        toast?.show({ message: t("system.users.updated", { email: form.email }), type: ToastType.info });
      }
      setForm(null);
    } catch (error) {
      setFormError(errorMessage(error));
    }
  };

  const toggleEnabled = async (user: SystemUser, next: boolean) => {
    try {
      await updateUser.mutateAsync({ memberId: user.member_id, version: user.version, patch: { enabled: next } });
      toast?.show({ message: t("system.users.updated", { email: user.email }), type: ToastType.info });
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  const confirmDelete = async () => {
    if (!deleting) return;
    try {
      await deleteUser.mutateAsync({ memberId: deleting.member_id, version: deleting.version });
      toast?.show({ message: t("system.users.deleted", { email: deleting.email }), type: ToastType.info });
      setDeleting(null);
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  const columns = useMemo<ExtendedDataTableColumnDef<SystemUser>[]>(
    () => [
      {
        id: "user",
        header: t("system.users.column.user"),
        size: 168,
        cell: ({ row }) => (
          <div className="flex flex-col">
            <span className="font-medium truncate">{row.original.display_name || row.original.email}</span>
            {(currentUser?.email === row.original.email ||
              (row.original.user_id !== undefined && currentUser?.id === row.original.user_id)) && (
              <span className="text-xs text-neutral-content-subtler">{t("system.users.self")}</span>
            )}
          </div>
        ),
      },
      {
        id: "email",
        header: t("system.users.column.email"),
        size: 205,
        cell: ({ row }) => <span className="truncate">{row.original.email}</span>,
      },
      {
        id: "roles",
        header: t("system.users.column.roles"),
        size: 190,
        cell: ({ row }) =>
          row.original.role_ids.length === 0 ? (
            <Badge variant="neutral">{t("system.users.unassigned")}</Badge>
          ) : (
            <div className="flex flex-wrap gap-tightest">
              {row.original.role_ids.map((id) => (
                <Badge key={id} variant="primary">
                  {roleName(id)}
                </Badge>
              ))}
            </div>
          ),
      },
      {
        id: "enabled",
        header: t("common.status"),
        size: 100,
        cell: ({ row }) => (
          <Toggle
            checked={row.original.enabled}
            onChange={(event) => toggleEnabled(row.original, event.target.checked)}
            aria-label={`${row.original.email} ${t("system.users.field.enabled")}`}
            data-testid={`mzs-user-toggle-${row.original.member_id}`}
          />
        ),
      },
      {
        id: "created_at",
        header: t("system.users.column.createdAt"),
        size: 148,
        cell: ({ row }) => (
          <span className="text-neutral-content-subtle">
            {row.original.created_at ? formatDateTime(row.original.created_at) : "—"}
          </span>
        ),
      },
      {
        id: "actions",
        header: t("common.actions"),
        size: 140,
        cell: ({ row }) => (
          <div className="flex items-center gap-tightest">
            <RowAction onClick={() => openEdit(row.original)} testId={`mzs-user-edit-${row.original.member_id}`}>
              {t("common.edit")}
            </RowAction>
            <RowAction
              danger
              onClick={() => setDeleting(row.original)}
              testId={`mzs-user-delete-${row.original.member_id}`}
            >
              {t("common.delete")}
            </RowAction>
          </div>
        ),
      },
    ],
    [t, roles, currentUser?.id],
  );

  if (accessLoading) return <LoadingState rows={6} />;
  if (!canManage) return <NoPermissionState />;

  const data = usersQuery.data;

  return (
    <SystemPageLayout
      title={t("system.users.title")}
      actions={
        <Button onClick={openCreate} data-testid="mzs-user-create">
          {t("system.users.create")}
        </Button>
      }
      filters={
        <>
          <SearchInput
            size="small"
            value={query}
            placeholder={t("system.users.search")}
            onChange={(event) => {
              setQuery(event.target.value);
              setPage(1);
            }}
            data-testid="mzs-user-search"
          />
          <Select
            size="small"
            value={enabledFilter}
            options={[
              { value: "", label: t("common.allStatus") },
              { value: "true", label: t("common.enabled") },
              { value: "false", label: t("common.disabled") },
            ]}
            onChange={(value: string) => {
              setEnabledFilter(value);
              setPage(1);
            }}
            dataTestid="mzs-user-status-filter"
            aria-label={t("common.status")}
          />
          <Select
            size="small"
            value={roleFilter}
            options={[
              { value: "" as const, label: t("common.allRoles") },
              ...roles.map((role) => ({ value: role.id, label: role.name })),
            ]}
            onChange={(value: number | "") => {
              setRoleFilter(value);
              setPage(1);
            }}
            dataTestid="mzs-user-role-filter"
            aria-label={t("system.users.column.roles")}
          />
        </>
      }
      footer={
        data ? (
          <TableFooter
            total={data.count}
            page={page}
            pageSize={pageSize}
            onPageChange={setPage}
            onPageSizeChange={(next) => {
              setPageSize(next);
              setPage(1);
            }}
          />
        ) : undefined
      }
    >
      {usersQuery.isLoading ? (
        <LoadingState rows={5} />
      ) : usersQuery.isError ? (
        <ErrorState error={usersQuery.error} onRetry={() => usersQuery.refetch()} />
      ) : (
        <DataTable
          data={data?.results ?? []}
          columns={columns}
          enableSorting={false}
          layoutScroll="page"
          getRowId={(row) => String(row.member_id)}
          emptyState={{ title: t("state.empty.title"), description: t("state.empty.description") }}
          dataTestId="mzs-users-table"
        />
      )}

      <ModalWindow
        open={form !== null}
        onOpenChange={(open) => {
          if (!open) setForm(null);
        }}
        title={form?.memberId === null ? t("system.users.createTitle") : t("system.users.editTitle")}
        size="small"
        dataTestId="mzs-user-modal"
        footer={
          <div className="flex justify-end gap-tight">
            <Button look="outlined" variant="neutral" onClick={() => setForm(null)}>
              {t("common.cancel")}
            </Button>
            <Button
              onClick={submitForm}
              waiting={createUser.isPending || updateUser.isPending}
              data-testid="mzs-user-save"
            >
              {t("common.save")}
            </Button>
          </div>
        }
      >
        {form && (
          <div className="flex flex-col gap-wide">
            <label className="flex flex-col gap-tightest text-sm">
              <span>
                {t("system.users.field.email")} <span className="text-negative-content">*</span>
              </span>
              <Input
                value={form.email}
                disabled={form.memberId !== null}
                invalid={!!formError && !form.email}
                onChange={(event) => setForm({ ...form, email: event.target.value })}
                data-testid="mzs-user-email"
              />
              {form.memberId === null && (
                <span className="text-xs text-neutral-content-subtler">{t("system.users.emailHint")}</span>
              )}
            </label>

            <label className="flex flex-col gap-tightest text-sm">
              <span>{t("system.users.field.displayName")}</span>
              <Input
                value={form.displayName}
                onChange={(event) => setForm({ ...form, displayName: event.target.value })}
                data-testid="mzs-user-name"
              />
            </label>

            <fieldset className="flex flex-col gap-tightest text-sm">
              <legend className="mb-tightest">{t("system.users.field.roles")}</legend>
              {roles.length === 0 ? (
                <span className="text-neutral-content-subtler">{t("common.none")}</span>
              ) : (
                roles.map((role) => (
                  <Checkbox
                    key={role.id}
                    checked={form.roleIds.includes(role.id)}
                    onChange={(event) => {
                      const next = event.target.checked
                        ? [...form.roleIds, role.id]
                        : form.roleIds.filter((id) => id !== role.id);
                      setForm({ ...form, roleIds: next });
                    }}
                    label={role.name}
                    description={role.description}
                    data-testid={`mzs-user-role-${role.key}`}
                  />
                ))
              )}
            </fieldset>

            <Toggle
              checked={form.enabled}
              onChange={(event) => setForm({ ...form, enabled: event.target.checked })}
              label={t("system.users.field.enabled")}
            />

            {formError && (
              <p className="text-sm text-negative-content" role="alert" data-testid="mzs-user-form-error">
                {formError}
              </p>
            )}
          </div>
        )}
      </ModalWindow>

      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(open) => {
          if (!open) setDeleting(null);
        }}
        title={t("system.users.deleteTitle")}
        okText={t("system.users.deleteAction")}
        cancelText={t("common.cancel")}
        buttonLook="negative"
        onOk={confirmDelete}
        dataTestId="mzs-user-delete-dialog"
      >
        {deleting ? t("system.users.deleteConfirm", { name: deleting.display_name || deleting.email }) : ""}
      </ConfirmDialog>
    </SystemPageLayout>
  );
};
