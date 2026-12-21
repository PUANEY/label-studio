/**
 * 系统管理 / 角色管理（对照截图 11、12）。
 * 内置角色不可删除、不可停用；权限通过抽屉提交有效权限码。
 */

import { useMemo, useState } from "react";
import {
  Badge,
  Button,
  ConfirmDialog,
  DataTable,
  Input,
  ModalWindow,
  SearchInput,
  Select,
  TextArea,
  Toggle,
  useToast,
  ToastType,
  type ExtendedDataTableColumnDef,
} from "@humansignal/ui";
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
import { RolePermissionsDrawer } from "./RolePermissionsDrawer";
import { CodeChip, RowAction, SystemPageLayout, TableFooter } from "./shared";

interface RoleFormState {
  id: number | null;
  key: string;
  name: string;
  description: string;
  enabled: boolean;
  version: number;
  system: boolean;
}

const emptyForm = (): RoleFormState => ({
  id: null,
  key: "",
  name: "",
  description: "",
  enabled: true,
  version: 1,
  system: false,
});

export const SystemRolesPage = () => {
  const { t } = useI18n();
  const toast = useToast();
  const errorMessage = useErrorMessage();
  const { has, isLoading: accessLoading } = usePermissions();
  const canManage = has("system.roles.manage");

  const [query, setQuery] = useState("");
  const [enabledFilter, setEnabledFilter] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [form, setForm] = useState<RoleFormState | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<SystemRole | null>(null);
  const [assigning, setAssigning] = useState<SystemRole | null>(null);

  const params = useMemo(
    () => ({
      q: query.trim() || undefined,
      enabled: enabledFilter === "" ? undefined : enabledFilter === "true",
      page,
      page_size: pageSize,
    }),
    [query, enabledFilter, page, pageSize],
  );

  const rolesQuery = useSystemRoles(params, { enabled: canManage });
  const createRole = useCreateSystemRole();
  const updateRole = useUpdateSystemRole();
  const deleteRole = useDeleteSystemRole();

  const openCreate = () => {
    setFormError(null);
    setForm(emptyForm());
  };

  const openEdit = (role: SystemRole) => {
    setFormError(null);
    setForm({
      id: role.id,
      key: role.key,
      name: role.name,
      description: role.description,
      enabled: role.enabled,
      version: role.version,
      system: role.system,
    });
  };

  const submitForm = async () => {
    if (!form) return;
    setFormError(null);
    try {
      if (form.id === null) {
        await createRole.mutateAsync({
          key: form.key.trim(),
          name: form.name.trim(),
          description: form.description.trim(),
          enabled: form.enabled,
        });
        toast?.show({ message: t("system.roles.created", { name: form.name.trim() }), type: ToastType.info });
      } else {
        await updateRole.mutateAsync({
          id: form.id,
          version: form.version,
          patch: { name: form.name.trim(), description: form.description.trim(), enabled: form.enabled },
        });
        toast?.show({ message: t("system.roles.updated", { name: form.name.trim() }), type: ToastType.info });
      }
      setForm(null);
    } catch (error) {
      setFormError(errorMessage(error));
    }
  };

  const toggleEnabled = async (role: SystemRole, next: boolean) => {
    try {
      await updateRole.mutateAsync({ id: role.id, version: role.version, patch: { enabled: next } });
      toast?.show({ message: t("system.roles.updated", { name: role.name }), type: ToastType.info });
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  const confirmDelete = async () => {
    if (!deleting) return;
    try {
      await deleteRole.mutateAsync({ id: deleting.id, version: deleting.version });
      toast?.show({ message: t("system.roles.deleted", { name: deleting.name }), type: ToastType.info });
      setDeleting(null);
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  const columns = useMemo<ExtendedDataTableColumnDef<SystemRole>[]>(
    () => [
      {
        id: "name",
        header: t("system.roles.column.name"),
        size: 220,
        cell: ({ row }) => (
          <div className="flex items-center gap-tight">
            <span className="font-medium truncate">{row.original.name}</span>
            {row.original.system && <Badge variant="primary">{t("system.roles.builtin")}</Badge>}
          </div>
        ),
      },
      {
        id: "key",
        header: t("system.roles.column.key"),
        size: 140,
        cell: ({ row }) => <CodeChip>{row.original.key}</CodeChip>,
      },
      {
        id: "description",
        header: t("system.roles.column.description"),
        size: 320,
        cell: ({ row }) => (
          <span className="text-neutral-content-subtle truncate" title={row.original.description}>
            {row.original.description}
          </span>
        ),
      },
      {
        id: "members",
        header: t("system.roles.column.members"),
        size: 100,
        cell: ({ row }) => <span className="tabular-nums">{row.original.member_count}</span>,
      },
      {
        id: "enabled",
        header: t("common.status"),
        size: 100,
        cell: ({ row }) => (
          <Toggle
            checked={row.original.enabled}
            disabled={row.original.system}
            onChange={(event) => toggleEnabled(row.original, event.target.checked)}
            aria-label={`${row.original.name} ${t("system.roles.field.enabled")}`}
            data-testid={`mzs-role-toggle-${row.original.key}`}
          />
        ),
      },
      {
        id: "created_at",
        header: t("system.roles.column.createdAt"),
        size: 180,
        cell: ({ row }) => (
          <span className="text-neutral-content-subtle">
            {row.original.created_at ? formatDateTime(row.original.created_at) : "—"}
          </span>
        ),
      },
      {
        id: "actions",
        header: t("common.actions"),
        size: 240,
        cell: ({ row }) => (
          <div className="flex items-center gap-tightest">
            <RowAction onClick={() => setAssigning(row.original)} testId={`mzs-role-assign-${row.original.key}`}>
              {t("system.roles.assign")}
            </RowAction>
            <RowAction onClick={() => openEdit(row.original)} testId={`mzs-role-edit-${row.original.key}`}>
              {t("common.edit")}
            </RowAction>
            <RowAction
              danger
              disabled={row.original.system}
              onClick={() => setDeleting(row.original)}
              testId={`mzs-role-delete-${row.original.key}`}
            >
              {t("common.delete")}
            </RowAction>
          </div>
        ),
      },
    ],
    [t],
  );

  if (accessLoading) return <LoadingState rows={6} />;
  if (!canManage) return <NoPermissionState />;

  const data = rolesQuery.data;

  return (
    <SystemPageLayout
      title={t("system.roles.title")}
      actions={
        <Button onClick={openCreate} data-testid="mzs-role-create">
          {t("system.roles.create")}
        </Button>
      }
      filters={
        <>
          <SearchInput
            size="small"
            value={query}
            placeholder={t("system.roles.search")}
            onChange={(event) => {
              setQuery(event.target.value);
              setPage(1);
            }}
            data-testid="mzs-role-search"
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
            dataTestid="mzs-role-status-filter"
            aria-label={t("common.status")}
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
      {rolesQuery.isLoading ? (
        <LoadingState rows={5} />
      ) : rolesQuery.isError ? (
        <ErrorState error={rolesQuery.error} onRetry={() => rolesQuery.refetch()} />
      ) : (
        <DataTable
          data={data?.results ?? []}
          columns={columns}
          enableSorting={false}
          layoutScroll="page"
          getRowId={(row) => String(row.id)}
          emptyState={{ title: t("state.empty.title"), description: t("state.empty.description") }}
          dataTestId="mzs-roles-table"
        />
      )}

      <ModalWindow
        open={form !== null}
        onOpenChange={(open) => {
          if (!open) setForm(null);
        }}
        title={form?.id === null ? t("system.roles.createTitle") : t("system.roles.editTitle")}
        size="small"
        dataTestId="mzs-role-modal"
        footer={
          <div className="flex justify-end gap-tight">
            <Button look="outlined" variant="neutral" onClick={() => setForm(null)}>
              {t("common.cancel")}
            </Button>
            <Button
              onClick={submitForm}
              waiting={createRole.isPending || updateRole.isPending}
              data-testid="mzs-role-save"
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
                {t("system.roles.field.key")} <span className="text-negative-content">*</span>
              </span>
              <Input
                value={form.key}
                disabled={form.id !== null}
                onChange={(event) => setForm({ ...form, key: event.target.value })}
                data-testid="mzs-role-key"
              />
              <span className="text-xs text-neutral-content-subtler">{t("system.roles.keyHint")}</span>
            </label>

            <label className="flex flex-col gap-tightest text-sm">
              <span>
                {t("system.roles.field.name")} <span className="text-negative-content">*</span>
              </span>
              <Input
                value={form.name}
                onChange={(event) => setForm({ ...form, name: event.target.value })}
                data-testid="mzs-role-name"
              />
            </label>

            <label className="flex flex-col gap-tightest text-sm">
              <span>{t("system.roles.field.description")}</span>
              <TextArea
                value={form.description}
                rows={3}
                onChange={(event) => setForm({ ...form, description: event.target.value })}
                data-testid="mzs-role-description"
              />
            </label>

            <Toggle
              checked={form.enabled}
              disabled={form.system}
              onChange={(event) => setForm({ ...form, enabled: event.target.checked })}
              label={t("system.roles.field.enabled")}
            />

            {formError && (
              <p className="text-sm text-negative-content" role="alert" data-testid="mzs-role-form-error">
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
        title={t("system.roles.deleteTitle")}
        okText={t("common.delete")}
        cancelText={t("common.cancel")}
        buttonLook="negative"
        onOk={confirmDelete}
        dataTestId="mzs-role-delete-dialog"
      >
        {deleting ? t("system.roles.deleteConfirm", { name: deleting.name }) : ""}
      </ConfirmDialog>

      <RolePermissionsDrawer
        role={assigning}
        open={assigning !== null}
        onOpenChange={(open) => {
          if (!open) setAssigning(null);
        }}
      />
    </SystemPageLayout>
  );
};
