/**
 * 系统管理 / 菜单管理（对照截图 13）。
 * 菜单只控制展示：route_key 与权限码都来自静态白名单，页面/按钮节点不加载外部链接或脚本。
 */

import { CaretDownOutlined, CaretRightOutlined, MinusOutlined, SearchOutlined } from "ant-design-icons5";
import {
  Alert,
  Button,
  Flex,
  Form,
  Input,
  InputNumber,
  message,
  Modal,
  Select,
  Skeleton,
  Switch,
  Tag,
  Typography,
} from "antd5";
import { useMemo, useState } from "react";
import { PERMISSION_CODES, ROUTES, ROUTE_KEYS } from "../../access/catalog";
import {
  useCreateSystemMenu,
  useDeleteSystemMenu,
  usePermissions,
  useSystemMenus,
  useUpdateSystemMenu,
} from "../../api/hooks";
import { ErrorState, NoPermissionState, useErrorMessage } from "../../components/StateViews";
import { pickTitle, useI18n } from "../../i18n";
import type { MenuNode, MenuNodeType, SystemMenuInput } from "../../types";
import { DangerConfirm, DataTable, type DataTableProps, EmptyState, FilterBar, StatusTag } from "../../ui";
import { CodeChip, RowAction, SystemPageLayout } from "./shared";

const TYPE_COLOR: Record<MenuNodeType, string> = {
  directory: "blue",
  page: "green",
  button: "purple",
};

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
  const [notifications, notificationHolder] = message.useMessage();
  const errorMessage = useErrorMessage();
  const { has, isLoading: accessLoading } = usePermissions();
  const canManage = has("system.menus.manage");

  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState<MenuNodeType | "">("");
  const [collapsed, setCollapsed] = useState<Set<number>>(new Set());
  const [form, setForm] = useState<MenuFormState | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<MenuNode | null>(null);

  const params = useMemo(
    () => ({
      q: query.trim() || undefined,
      type: typeFilter || undefined,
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
    if (form.type === "page" && !form.route_key) {
      setFormError(t("system.menus.routeRequired"));
      return;
    }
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
        void notifications.success(t("system.menus.created", { name: payload.title_zh }));
      } else {
        await updateMenu.mutateAsync({ id: form.id, version: form.version, patch: payload });
        void notifications.success(t("system.menus.updated", { name: payload.title_zh }));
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
      void notifications.success(t("system.menus.deleted", { name: deleting.title_zh }));
      setDeleting(null);
    } catch (error) {
      void notifications.error(errorMessage(error));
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

  const typeOptions = (["directory", "page", "button"] as const).map((value) => ({
    value,
    label: t(`system.menus.type.${value}`),
  }));

  const columns: DataTableProps<MenuRow>["columns"] = [
    {
      key: "name",
      title: t("system.menus.column.name"),
      width: 194,
      ellipsis: { showTitle: true },
      render: (_, node) => {
        const title = pickTitle(node, locale);
        const expanded = !collapsed.has(node.id);
        return (
          <Flex align="center" gap={8} style={{ paddingInlineStart: Math.min(node.depth, 5) * 20 }}>
            {node.hasChildren ? (
              <Button
                size="small"
                type="text"
                aria-label={title}
                aria-expanded={expanded}
                onClick={() => toggleCollapse(node.id)}
                icon={expanded ? <CaretDownOutlined /> : <CaretRightOutlined />}
              />
            ) : (
              <Typography.Text type="secondary" aria-hidden="true" style={{ width: 24, textAlign: "center" }}>
                <MinusOutlined />
              </Typography.Text>
            )}
            <Typography.Text ellipsis={{ tooltip: title }}>{title}</Typography.Text>
          </Flex>
        );
      },
    },
    {
      key: "type",
      title: t("system.menus.column.type"),
      width: 120,
      render: (_, node) => <Tag color={TYPE_COLOR[node.type]}>{t(`system.menus.type.${node.type}`)}</Tag>,
    },
    {
      key: "route",
      title: t("system.menus.column.route"),
      width: 190,
      render: (_, node) =>
        node.route_key ? <CodeChip>{ROUTES[node.route_key]?.path ?? node.route_key}</CodeChip> : "—",
    },
    {
      key: "permission",
      title: t("system.menus.column.permission"),
      width: 190,
      render: (_, node) => (node.permission ? <CodeChip>{node.permission}</CodeChip> : "—"),
    },
    {
      key: "order",
      title: t("system.menus.column.order"),
      dataIndex: "order",
      width: 80,
    },
    {
      key: "enabled",
      title: t("common.status"),
      width: 110,
      render: (_, node) => (
        <StatusTag tone={node.enabled === false ? "neutral" : "success"}>
          {t(node.enabled === false ? "common.disabled" : "common.enabled")}
        </StatusTag>
      ),
    },
    {
      key: "actions",
      title: t("common.actions"),
      width: 245,
      fixed: "right",
      render: (_, node) => (
        <Flex align="center" gap={4}>
          <RowAction onClick={() => openCreate(node)} testId={`mzs-menu-add-child-${node.key}`}>
            {t("system.menus.addChild")}
          </RowAction>
          <RowAction onClick={() => openEdit(node)} testId={`mzs-menu-edit-${node.key}`}>
            {t("common.edit")}
          </RowAction>
          <RowAction
            danger
            disabled={node.system === true || node.hasChildren}
            onClick={() => setDeleting(node)}
            testId={`mzs-menu-delete-${node.key}`}
          >
            {t("common.delete")}
          </RowAction>
        </Flex>
      ),
    },
  ];

  const saving = createMenu.isPending || updateMenu.isPending;
  if (accessLoading) return <Skeleton active aria-label={t("common.loading")} paragraph={{ rows: 6 }} />;
  if (!canManage) return <NoPermissionState />;

  return (
    <SystemPageLayout
      title={t("system.menus.title")}
      actions={
        <Button type="primary" onClick={() => openCreate(null)} data-testid="mzs-menu-create">
          {t("system.menus.create")}
        </Button>
      }
      footer={
        menusQuery.data && (
          <Flex justify="end" data-testid="mzs-table-footer">
            <Typography.Text type="secondary">{t("common.total", { n: menusQuery.data.count })}</Typography.Text>
          </Flex>
        )
      }
      filters={
        <FilterBar label={t("system.menus.title")}>
          <Input
            allowClear
            prefix={<SearchOutlined />}
            value={query}
            placeholder={t("system.menus.search")}
            style={{ width: "min(260px, 100%)" }}
            aria-label={t("system.menus.search")}
            onChange={(event) => setQuery(event.target.value)}
            data-testid="mzs-menu-search"
          />
          <Select
            value={typeFilter}
            style={{ minWidth: 140 }}
            options={[{ value: "", label: t("common.allTypes") }, ...typeOptions]}
            onChange={setTypeFilter}
            data-testid="mzs-menu-type-filter"
            aria-label={t("system.menus.column.type")}
          />
        </FilterBar>
      }
    >
      {notificationHolder}
      {menusQuery.isLoading ? (
        <Skeleton active aria-label={t("common.loading")} paragraph={{ rows: 6 }} />
      ) : menusQuery.isError ? (
        <ErrorState error={menusQuery.error} onRetry={() => menusQuery.refetch()} />
      ) : (
        <div data-testid="mzs-menus-table">
          <DataTable
            dataSource={rows}
            columns={columns}
            rowKey="id"
            scroll={{ x: 1129 }}
            locale={{
              emptyText: (
                <EmptyState
                  description={
                    <>
                      <Typography.Text strong>{t("state.empty.title")}</Typography.Text>
                      <br />
                      {t("state.empty.description")}
                    </>
                  }
                />
              ),
            }}
          />
        </div>
      )}

      <Modal
        open={form !== null}
        onCancel={() => setForm(null)}
        closable={!saving}
        keyboard={!saving}
        maskClosable={false}
        title={
          form?.id
            ? t("system.menus.editTitle")
            : form?.parent_id
              ? t("system.menus.createChildTitle", {
                  name: nodes.find((node) => node.id === form.parent_id)?.title_zh ?? "",
                })
              : t("system.menus.createTitle")
        }
        width={520}
        okText={t("common.save")}
        cancelText={t("common.cancel")}
        confirmLoading={saving}
        cancelButtonProps={{ disabled: saving }}
        okButtonProps={{
          htmlType: "submit",
          form: "mzs-system-menu-form",
          disabled: saving,
          ...{ "data-testid": "mzs-menu-save" },
        }}
      >
        {form && (
          <Form
            id="mzs-system-menu-form"
            layout="vertical"
            disabled={saving}
            onFinish={submitForm}
            data-testid="mzs-menu-modal"
          >
            <Form.Item label={t("system.menus.field.type")} htmlFor="mzs-menu-type">
              <Select
                id="mzs-menu-type"
                value={form.type}
                options={typeOptions}
                onChange={(value: MenuNodeType) =>
                  setForm({ ...form, type: value, route_key: value === "page" ? form.route_key : null })
                }
                data-testid="mzs-menu-type"
              />
            </Form.Item>

            <Form.Item label={t("system.menus.field.parent")} htmlFor="mzs-menu-parent">
              <Select
                id="mzs-menu-parent"
                value={form.parent_id ?? ""}
                options={[
                  { value: "", label: t("system.menus.parentRoot") },
                  ...parentOptions.filter((option) => option.value !== form.id),
                ]}
                onChange={(value: number | "") => setForm({ ...form, parent_id: value === "" ? null : Number(value) })}
                data-testid="mzs-menu-parent"
              />
            </Form.Item>

            <Form.Item label={t("system.menus.field.titleZh")} htmlFor="mzs-menu-title-zh" required>
              <Input
                id="mzs-menu-title-zh"
                value={form.title_zh}
                onChange={(event) => setForm({ ...form, title_zh: event.target.value })}
                data-testid="mzs-menu-title-zh"
              />
            </Form.Item>

            <Form.Item label={t("system.menus.field.titleEn")} htmlFor="mzs-menu-title-en" required>
              <Input
                id="mzs-menu-title-en"
                value={form.title_en}
                onChange={(event) => setForm({ ...form, title_en: event.target.value })}
                data-testid="mzs-menu-title-en"
              />
            </Form.Item>

            <Form.Item label={t("system.menus.field.key")} htmlFor="mzs-menu-key" required>
              <Input
                id="mzs-menu-key"
                value={form.key}
                onChange={(event) => setForm({ ...form, key: event.target.value })}
                data-testid="mzs-menu-key"
              />
            </Form.Item>

            {form.type === "page" && (
              <Form.Item
                label={t("system.menus.field.route")}
                htmlFor="mzs-menu-route"
                required
                extra={t("system.menus.routeHint")}
              >
                <Select
                  id="mzs-menu-route"
                  value={form.route_key ?? undefined}
                  placeholder={t("system.menus.routePlaceholder")}
                  options={ROUTE_KEYS.map((key) => ({
                    value: key,
                    label: `${ROUTES[key].path}${ROUTES[key].available ? "" : ` (${t("shell.comingSoon")})`}`,
                  }))}
                  onChange={(value: string) => setForm({ ...form, route_key: value || null })}
                  data-testid="mzs-menu-route"
                />
              </Form.Item>
            )}

            <Form.Item label={t("system.menus.field.permission")} htmlFor="mzs-menu-permission">
              <Select
                id="mzs-menu-permission"
                value={form.permission ?? ""}
                showSearch
                optionFilterProp="label"
                options={[
                  { value: "", label: t("system.menus.permissionNone") },
                  ...PERMISSION_CODES.map((code) => ({ value: code, label: code })),
                ]}
                onChange={(value: string) => setForm({ ...form, permission: value || null })}
                data-testid="mzs-menu-permission"
              />
            </Form.Item>

            <Form.Item label={t("system.menus.field.order")} htmlFor="mzs-menu-order">
              <InputNumber
                id="mzs-menu-order"
                value={form.order ?? 0}
                onChange={(value) => setForm({ ...form, order: value ?? 0 })}
                data-testid="mzs-menu-order"
              />
            </Form.Item>

            <Form.Item
              label={t("system.menus.field.enabled")}
              htmlFor="mzs-menu-enabled"
              extra={form.system && t("system.menus.builtin")}
            >
              <Switch
                id="mzs-menu-enabled"
                aria-label={t("system.menus.field.enabled")}
                checked={form.enabled !== false}
                disabled={form.system || saving}
                onChange={(enabled) => setForm({ ...form, enabled })}
              />
            </Form.Item>

            {formError && <Alert type="error" showIcon message={formError} data-testid="mzs-menu-form-error" />}
          </Form>
        )}
      </Modal>

      <DangerConfirm
        open={deleting !== null}
        onCancel={() => setDeleting(null)}
        title={t("system.menus.deleteTitle")}
        confirmText={t("common.delete")}
        cancelText={t("common.cancel")}
        loading={deleteMenu.isPending}
        onConfirm={confirmDelete}
      >
        <div data-testid="mzs-menu-delete-dialog">
          {deleting ? t("system.menus.deleteConfirm", { name: pickTitle(deleting, locale) }) : ""}
        </div>
      </DangerConfirm>
    </SystemPageLayout>
  );
};
