/**
 * 系统管理 / 菜单管理（对照截图 13）。
 * 菜单只控制展示：route_key 与权限码都来自静态白名单，页面/按钮节点不加载外部链接或脚本。
 */

import { useMemo, useState } from "react";
import {
  Badge,
  Button,
  ConfirmDialog,
  DataTable,
  Input,
  ModalWindow,
  NumberInput,
  SearchInput,
  Select,
  Toggle,
  useToast,
  ToastType,
  type ExtendedDataTableColumnDef,
} from "@humansignal/ui";
import { CaretDownIcon, CaretRightIcon, MinusIcon } from "@phosphor-icons/react";
import { PERMISSION_CODES, ROUTES, ROUTE_KEYS } from "../../access/catalog";
import {
  useCreateSystemMenu,
  useDeleteSystemMenu,
  usePermissions,
  useSystemMenus,
  useUpdateSystemMenu,
} from "../../api/hooks";
import { ErrorState, LoadingState, NoPermissionState, useErrorMessage } from "../../components/StateViews";
import { pickTitle, useI18n, type I18nKey } from "../../i18n";
import type { MenuNode, MenuNodeType, SystemMenuInput } from "../../types";
import { CodeChip, RowAction, SystemPageLayout, TableFooter } from "./shared";

const TYPE_VARIANT: Record<MenuNodeType, "primary" | "positive" | "plum"> = {
  directory: "primary",
  page: "positive",
  button: "plum",
};

const DEPTH_PADDING = ["pl-0", "pl-5", "pl-10", "pl-15", "pl-20", "pl-25"];

interface MenuRow extends MenuNode {
  depth: number;
  hasChildren: boolean;
}

const buildRows = (nodes: MenuNode[], collapsed: ReadonlySet<number>): MenuRow[] => {
  const byId = new Map(nodes.map((node) => [node.id, node]));
  const childrenOf = new Map<number | null, MenuNode[]>();

  for (const node of nodes) {
    const parentId = node.parent_id !== null && byId.has(node.parent_id) ? node.parent_id : null;
    const list = childrenOf.get(parentId) ?? [];
    list.push(node);
    childrenOf.set(parentId, list);
  }

  const rows: MenuRow[] = [];
  const walk = (parentId: number | null, depth: number) => {
    const children = (childrenOf.get(parentId) ?? []).sort((a, b) => a.order - b.order || a.id - b.id);
    for (const node of children) {
      const hasChildren = (childrenOf.get(node.id) ?? []).length > 0;
      rows.push({ ...node, depth, hasChildren });
      if (hasChildren && !collapsed.has(node.id)) walk(node.id, depth + 1);
    }
  };
  walk(null, 0);

  return rows;
};

interface MenuFormState extends SystemMenuInput {
  id: number | null;
  version: number;
  system: boolean;
}

const emptyForm = (parentId: number | null): MenuFormState => ({
  id: null,
  version: 1,
  system: false,
  type: "page",
  key: "",
  parent_id: parentId,
  title_zh: "",
  title_en: "",
  route_key: null,
  permission: null,
  order: 100,
  enabled: true,
});

export const SystemMenusPage = () => {
  const { t, locale } = useI18n();
  const toast = useToast();
  const errorMessage = useErrorMessage();
  const { has, isLoading: accessLoading } = usePermissions();
  const canManage = has("system.menus.manage");

  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [collapsed, setCollapsed] = useState<Set<number>>(new Set());
  const [form, setForm] = useState<MenuFormState | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<MenuNode | null>(null);

  const params = useMemo(
    () => ({
      q: query.trim() || undefined,
      type: (typeFilter || undefined) as MenuNodeType | undefined,
      page: 1,
      page_size: 100,
    }),
    [query, typeFilter],
  );

  const menusQuery = useSystemMenus(params, { enabled: canManage });
  const createMenu = useCreateSystemMenu();
  const updateMenu = useUpdateSystemMenu();
  const deleteMenu = useDeleteSystemMenu();

  const nodes = useMemo(() => menusQuery.data?.results ?? [], [menusQuery.data]);
  const rows = useMemo(() => buildRows(nodes, collapsed), [nodes, collapsed]);
  const parentOptions = useMemo(
    () =>
      nodes
        .filter((node) => node.type !== "button")
        .map((node) => ({ value: node.id, label: pickTitle(node, locale) })),
    [nodes, locale],
  );

  const openCreate = (parent: MenuNode | null) => {
    setFormError(null);
    setForm(emptyForm(parent?.id ?? null));
  };

  const openEdit = (node: MenuNode) => {
    setFormError(null);
    setForm({
      id: node.id,
      version: node.version ?? 1,
      system: node.system === true,
      type: node.type,
      key: node.key,
      parent_id: node.parent_id,
      title_zh: node.title_zh,
      title_en: node.title_en,
      route_key: node.route_key,
      permission: node.permission,
      order: node.order,
      enabled: node.enabled !== false,
    });
  };

  const submitForm = async () => {
    if (!form) return;
    setFormError(null);
    const payload: SystemMenuInput = {
      type: form.type,
      key: form.key.trim(),
      parent_id: form.parent_id || null,
      title_zh: form.title_zh.trim(),
      title_en: form.title_en.trim(),
      route_key: form.type === "page" ? (form.route_key ?? null) : null,
      permission: form.permission || null,
      order: Number(form.order ?? 0),
      enabled: form.enabled,
    };

    try {
      if (form.id === null) {
        await createMenu.mutateAsync(payload);
        toast?.show({ message: t("system.menus.created", { name: payload.title_zh }), type: ToastType.info });
      } else {
        await updateMenu.mutateAsync({ id: form.id, version: form.version, patch: payload });
        toast?.show({ message: t("system.menus.updated", { name: payload.title_zh }), type: ToastType.info });
      }
      setForm(null);
    } catch (error) {
      setFormError(errorMessage(error));
    }
  };

  const confirmDelete = async () => {
    if (!deleting) return;
    try {
      await deleteMenu.mutateAsync({ id: deleting.id, version: deleting.version ?? 1 });
      toast?.show({ message: t("system.menus.deleted", { name: deleting.title_zh }), type: ToastType.info });
      setDeleting(null);
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  const toggleCollapse = (id: number) => {
    setCollapsed((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const columns = useMemo<ExtendedDataTableColumnDef<MenuRow>[]>(
    () => [
      {
        id: "name",
        header: t("system.menus.column.name"),
        size: 194,
        cell: ({ row }) => {
          const node = row.original;
          const title = pickTitle(node, locale);
          return (
            <div
              className={`flex items-center gap-tight ${DEPTH_PADDING[Math.min(node.depth, DEPTH_PADDING.length - 1)]}`}
            >
              {node.hasChildren ? (
                <Button
                  size="smaller"
                  look="ghost"
                  variant="neutral"
                  className="w-6 h-6 px-0"
                  aria-label={title}
                  aria-expanded={!collapsed.has(node.id)}
                  onClick={() => toggleCollapse(node.id)}
                  leading={collapsed.has(node.id) ? <CaretRightIcon /> : <CaretDownIcon />}
                />
              ) : (
                <MinusIcon className="w-6 h-6 shrink-0 text-neutral-content-subtlest" aria-hidden="true" />
              )}
              <span className="truncate">{title}</span>
            </div>
          );
        },
      },
      {
        id: "type",
        header: t("system.menus.column.type"),
        size: 90,
        cell: ({ row }) => (
          <Badge variant={TYPE_VARIANT[row.original.type]}>
            {t(`system.menus.type.${row.original.type}` as I18nKey)}
          </Badge>
        ),
      },
      {
        id: "route",
        header: t("system.menus.column.route"),
        size: 160,
        cell: ({ row }) =>
          row.original.route_key ? (
            <CodeChip>{ROUTES[row.original.route_key]?.path ?? row.original.route_key}</CodeChip>
          ) : (
            <span>—</span>
          ),
      },
      {
        id: "permission",
        header: t("system.menus.column.permission"),
        size: 175,
        cell: ({ row }) => (row.original.permission ? <CodeChip>{row.original.permission}</CodeChip> : <span>—</span>),
      },
      {
        id: "order",
        header: t("system.menus.column.order"),
        size: 66,
        cell: ({ row }) => <span className="tabular-nums">{row.original.order}</span>,
      },
      {
        id: "enabled",
        header: t("common.status"),
        size: 90,
        cell: ({ row }) => (
          <Badge variant={row.original.enabled === false ? "neutral" : "positive"}>
            {row.original.enabled === false ? t("common.disabled") : t("common.enabled")}
          </Badge>
        ),
      },
      {
        id: "actions",
        header: t("common.actions"),
        size: 195,
        cell: ({ row }) => (
          <div className="flex items-center gap-tightest">
            <RowAction onClick={() => openCreate(row.original)} testId={`mzs-menu-add-child-${row.original.key}`}>
              {t("system.menus.addChild")}
            </RowAction>
            <RowAction onClick={() => openEdit(row.original)} testId={`mzs-menu-edit-${row.original.key}`}>
              {t("common.edit")}
            </RowAction>
            <RowAction
              danger
              // 内置节点受保护（409 SYSTEM_MENU_PROTECTED）；有子项的节点服务端会以 MENU_NOT_EMPTY 拒绝。
              disabled={row.original.system === true || row.original.hasChildren}
              onClick={() => setDeleting(row.original)}
              testId={`mzs-menu-delete-${row.original.key}`}
            >
              {t("common.delete")}
            </RowAction>
          </div>
        ),
      },
    ],
    [t, locale, collapsed, nodes],
  );

  if (accessLoading) return <LoadingState rows={6} />;
  if (!canManage) return <NoPermissionState />;

  return (
    <SystemPageLayout
      title={t("system.menus.title")}
      actions={
        <Button onClick={() => openCreate(null)} data-testid="mzs-menu-create">
          {t("system.menus.create")}
        </Button>
      }
      filters={
        <>
          <SearchInput
            size="small"
            value={query}
            placeholder={t("system.menus.search")}
            onChange={(event) => setQuery(event.target.value)}
            data-testid="mzs-menu-search"
          />
          <Select
            size="small"
            value={typeFilter}
            options={[
              { value: "", label: t("common.allTypes") },
              { value: "directory", label: t("system.menus.type.directory") },
              { value: "page", label: t("system.menus.type.page") },
              { value: "button", label: t("system.menus.type.button") },
            ]}
            onChange={(value: string) => setTypeFilter(value)}
            dataTestid="mzs-menu-type-filter"
            aria-label={t("system.menus.column.type")}
          />
        </>
      }
      footer={
        menusQuery.data ? (
          <TableFooter
            total={menusQuery.data.count}
            page={1}
            pageSize={100}
            onPageChange={() => undefined}
            onPageSizeChange={() => undefined}
          />
        ) : undefined
      }
    >
      {menusQuery.isLoading ? (
        <LoadingState rows={6} />
      ) : menusQuery.isError ? (
        <ErrorState error={menusQuery.error} onRetry={() => menusQuery.refetch()} />
      ) : (
        <DataTable
          data={rows}
          columns={columns}
          enableSorting={false}
          layoutScroll="page"
          getRowId={(row) => String(row.id)}
          emptyState={{ title: t("state.empty.title"), description: t("state.empty.description") }}
          dataTestId="mzs-menus-table"
        />
      )}

      <ModalWindow
        open={form !== null}
        onOpenChange={(open) => {
          if (!open) setForm(null);
        }}
        title={
          form?.id
            ? t("system.menus.editTitle")
            : form?.parent_id
              ? t("system.menus.createChildTitle", {
                  name: nodes.find((node) => node.id === form.parent_id)?.title_zh ?? "",
                })
              : t("system.menus.createTitle")
        }
        size="small"
        dataTestId="mzs-menu-modal"
        footer={
          <div className="flex justify-end gap-tight">
            <Button look="outlined" variant="neutral" onClick={() => setForm(null)}>
              {t("common.cancel")}
            </Button>
            <Button
              onClick={submitForm}
              waiting={createMenu.isPending || updateMenu.isPending}
              data-testid="mzs-menu-save"
            >
              {t("common.save")}
            </Button>
          </div>
        }
      >
        {form && (
          <div className="flex flex-col gap-wide">
            <label className="flex flex-col gap-tightest text-sm">
              <span>{t("system.menus.field.type")}</span>
              <Select
                value={form.type}
                options={[
                  { value: "directory", label: t("system.menus.type.directory") },
                  { value: "page", label: t("system.menus.type.page") },
                  { value: "button", label: t("system.menus.type.button") },
                ]}
                onChange={(value: MenuNodeType) =>
                  setForm({ ...form, type: value, route_key: value === "page" ? form.route_key : null })
                }
                dataTestid="mzs-menu-type"
              />
            </label>

            <label className="flex flex-col gap-tightest text-sm">
              <span>{t("system.menus.field.parent")}</span>
              <Select
                value={form.parent_id ?? ""}
                options={[
                  { value: "", label: t("system.menus.parentRoot") },
                  ...parentOptions.filter((option) => option.value !== form.id),
                ]}
                onChange={(value: number | "") => setForm({ ...form, parent_id: value === "" ? null : Number(value) })}
                dataTestid="mzs-menu-parent"
              />
            </label>

            <label className="flex flex-col gap-tightest text-sm">
              <span>
                {t("system.menus.field.titleZh")} <span className="text-negative-content">*</span>
              </span>
              <Input
                value={form.title_zh}
                onChange={(event) => setForm({ ...form, title_zh: event.target.value })}
                data-testid="mzs-menu-title-zh"
              />
            </label>

            <label className="flex flex-col gap-tightest text-sm">
              <span>
                {t("system.menus.field.titleEn")} <span className="text-negative-content">*</span>
              </span>
              <Input
                value={form.title_en}
                onChange={(event) => setForm({ ...form, title_en: event.target.value })}
                data-testid="mzs-menu-title-en"
              />
            </label>

            <label className="flex flex-col gap-tightest text-sm">
              <span>
                {t("system.menus.field.key")} <span className="text-negative-content">*</span>
              </span>
              <Input
                value={form.key}
                onChange={(event) => setForm({ ...form, key: event.target.value })}
                data-testid="mzs-menu-key"
              />
            </label>

            {form.type === "page" && (
              <label className="flex flex-col gap-tightest text-sm">
                <span>{t("system.menus.field.route")}</span>
                <Select
                  value={form.route_key ?? ""}
                  options={[
                    { value: "", label: t("system.menus.routeNone") },
                    ...ROUTE_KEYS.map((key) => ({
                      value: key,
                      label: `${ROUTES[key].path}${ROUTES[key].available ? "" : ` (${t("shell.comingSoon")})`}`,
                    })),
                  ]}
                  onChange={(value: string) => setForm({ ...form, route_key: value || null })}
                  dataTestid="mzs-menu-route"
                />
                <span className="text-xs text-neutral-content-subtler">{t("system.menus.routeHint")}</span>
              </label>
            )}

            <label className="flex flex-col gap-tightest text-sm">
              <span>{t("system.menus.field.permission")}</span>
              <Select
                value={form.permission ?? ""}
                searchable
                options={[
                  { value: "", label: t("system.menus.permissionNone") },
                  ...PERMISSION_CODES.map((code) => ({ value: code, label: code })),
                ]}
                onChange={(value: string) => setForm({ ...form, permission: value || null })}
                dataTestid="mzs-menu-permission"
              />
            </label>

            <label className="flex flex-col gap-tightest text-sm">
              <span>{t("system.menus.field.order")}</span>
              <NumberInput
                value={form.order ?? 0}
                onValueChange={(value) => setForm({ ...form, order: value ?? 0 })}
                data-testid="mzs-menu-order"
              />
            </label>

            <Toggle
              checked={form.enabled !== false}
              disabled={form.system}
              onChange={(event) => setForm({ ...form, enabled: event.target.checked })}
              label={t("system.menus.field.enabled")}
            />
            {form.system && <span className="text-xs text-neutral-content-subtler">{t("system.menus.builtin")}</span>}

            {formError && (
              <p className="text-sm text-negative-content" role="alert" data-testid="mzs-menu-form-error">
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
        title={t("system.menus.deleteTitle")}
        okText={t("common.delete")}
        cancelText={t("common.cancel")}
        buttonLook="negative"
        onOk={confirmDelete}
        dataTestId="mzs-menu-delete-dialog"
      >
        {deleting ? t("system.menus.deleteConfirm", { name: pickTitle(deleting, locale) }) : ""}
      </ConfirmDialog>
    </SystemPageLayout>
  );
};
