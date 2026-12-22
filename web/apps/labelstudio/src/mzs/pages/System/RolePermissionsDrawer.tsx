/**
 * 分配权限抽屉（对照截图 12）。
 * 树只用于展示层级：提交时只发有效权限码，菜单节点是否可见不影响授权结果。
 */

import { useEffect, useMemo, useState } from "react";
import { CaretDownOutlined, CaretRightOutlined } from "ant-design-icons5";
import { Alert, Button, Checkbox, Flex, Typography, notification } from "antd5";
import { isPermissionCode, PERMISSION_CATALOG } from "../../access/catalog";
import { useSaveRolePermissions } from "../../api/hooks";
import { useErrorMessage } from "../../components/StateViews";
import { useI18n } from "../../i18n";
import type { PermissionCatalogNode, SystemRole } from "../../types";
import { PageDrawer } from "../../ui";

const ownCodes = (node: PermissionCatalogNode): string[] => [
  ...(node.code ? [node.code] : []),
  ...(node.children ?? []).flatMap(ownCodes),
];

/** 层级缩进用 token 间距类，避免内联样式。 */
const DEPTH_PADDING = ["pl-0", "pl-5", "pl-10", "pl-15", "pl-20", "pl-25"];

const PermissionNode = ({
  node,
  depth,
  selected,
  onToggle,
  expanded,
  onToggleExpand,
  disabled,
  path,
}: {
  node: PermissionCatalogNode;
  depth: number;
  selected: ReadonlySet<string>;
  onToggle: (codes: string[], next: boolean) => void;
  expanded: ReadonlySet<string>;
  onToggleExpand: (path: string) => void;
  disabled: boolean;
  path: string;
}) => {
  const { locale } = useI18n();
  const codes = ownCodes(node);
  const allSelected = codes.length > 0 && codes.every((code) => selected.has(code));
  const someSelected = codes.some((code) => selected.has(code));
  const hasChildren = (node.children?.length ?? 0) > 0;
  const isExpanded = expanded.has(path);
  const title = locale === "zh-CN" ? node.title_zh : node.title_en;

  return (
    <div className="flex flex-col">
      <div
        className={`flex items-center gap-tight py-tight text-sm ${DEPTH_PADDING[Math.min(depth, DEPTH_PADDING.length - 1)]}`}
      >
        {hasChildren ? (
          <Button
            size="small"
            type="text"
            aria-label={title}
            aria-expanded={isExpanded}
            onClick={() => onToggleExpand(path)}
            icon={isExpanded ? <CaretDownOutlined /> : <CaretRightOutlined />}
          />
        ) : (
          <span className="w-6 shrink-0" aria-hidden="true" />
        )}
        <Checkbox
          checked={allSelected}
          indeterminate={!allSelected && someSelected}
          disabled={disabled}
          onChange={(event) => onToggle(codes, event.target.checked)}
          data-testid={`mzs-perm-${node.code ?? path}`}
        >
          <Flex align="center" gap="small" wrap>
            <span>{title}</span>
            {node.code && <Typography.Text code>{node.code}</Typography.Text>}
          </Flex>
        </Checkbox>
      </div>
      {hasChildren &&
        isExpanded &&
        node.children?.map((child, index) => (
          <PermissionNode
            key={`${path}-${index}`}
            node={child}
            depth={depth + 1}
            selected={selected}
            onToggle={onToggle}
            expanded={expanded}
            onToggleExpand={onToggleExpand}
            disabled={disabled}
            path={`${path}-${index}`}
          />
        ))}
    </div>
  );
};

export const RolePermissionsDrawer = ({
  role,
  open,
  onOpenChange,
}: {
  role: SystemRole | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) => {
  const { t } = useI18n();
  const [notice, noticeHolder] = notification.useNotification();
  const errorMessage = useErrorMessage();
  const save = useSaveRolePermissions();
  const [saveError, setSaveError] = useState<string | null>(null);
  const editable = Boolean(role && role.key !== "admin");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [expanded, setExpanded] = useState<Set<string>>(new Set(["0", "1", "1-0", "2", "2-0", "3", "3-0", "4", "5"]));

  useEffect(() => {
    setSelected(new Set(role?.permission_codes.filter(isPermissionCode) ?? []));
    setSaveError(null);
  }, [role, open]);

  const onToggle = (codes: string[], next: boolean) => {
    if (!editable || save.isPending) return;
    setSelected((current) => {
      const updated = new Set(current);
      for (const code of codes) {
        if (next) updated.add(code);
        else updated.delete(code);
      }
      return updated;
    });
  };

  const onToggleExpand = (path: string) => {
    setExpanded((current) => {
      const updated = new Set(current);
      if (updated.has(path)) updated.delete(path);
      else updated.add(path);
      return updated;
    });
  };

  const count = useMemo(() => selected.size, [selected]);

  const submit = async () => {
    if (!role || !editable || save.isPending) return;
    setSaveError(null);
    try {
      await save.mutateAsync({ id: role.id, version: role.version, codes: [...selected] });
      notice.success({
        message: t("system.roles.permissionsSaved", { name: role.name }),
        placement: "bottomRight",
      });
      onOpenChange(false);
    } catch (error) {
      setSaveError(errorMessage(error));
    }
  };

  return (
    <>
      {noticeHolder}
      <PageDrawer
        open={open}
        onClose={() => {
          if (!save.isPending) onOpenChange(false);
        }}
        closable={!save.isPending}
        keyboard={!save.isPending}
        title={role ? t("system.roles.permissionsTitle", { name: role.name }) : ""}
        width="min(560px, 100vw)"
        footer={
          <Flex align="center" justify="space-between" gap="small" wrap>
            <Typography.Text type="secondary">{t("system.roles.permissionsCount", { n: count })}</Typography.Text>
            <Flex gap="small">
              <Button disabled={save.isPending} onClick={() => onOpenChange(false)}>
                {t("common.cancel")}
              </Button>
              <Button
                type="primary"
                disabled={!editable}
                onClick={submit}
                loading={save.isPending}
                data-testid="mzs-perm-save"
              >
                {t("common.save")}
              </Button>
            </Flex>
          </Flex>
        }
      >
        <Flex vertical gap="small" data-testid="mzs-permissions-drawer">
          <Typography.Text type="secondary">{t("system.roles.permissionsHint")}</Typography.Text>
          {saveError && <Alert type="error" showIcon message={saveError} />}
          <div>
            {PERMISSION_CATALOG.map((node, index) => (
              <PermissionNode
                key={String(index)}
                node={node}
                depth={0}
                selected={selected}
                onToggle={onToggle}
                expanded={expanded}
                onToggleExpand={onToggleExpand}
                disabled={!editable || save.isPending}
                path={String(index)}
              />
            ))}
          </div>
        </Flex>
      </PageDrawer>
    </>
  );
};
