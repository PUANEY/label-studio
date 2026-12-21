/**
 * 分配权限抽屉（对照截图 12）。
 * 树只用于展示层级：提交时只发有效权限码，菜单节点是否可见不影响授权结果。
 */

import { useEffect, useMemo, useState } from "react";
import { Button, Checkbox, Drawer, useToast, ToastType } from "@humansignal/ui";
import { CaretDownIcon, CaretRightIcon } from "@phosphor-icons/react";
import { PERMISSION_CATALOG } from "../../access/catalog";
import { useSaveRolePermissions } from "../../api/hooks";
import { useErrorMessage } from "../../components/StateViews";
import { useI18n } from "../../i18n";
import type { PermissionCatalogNode, SystemRole } from "../../types";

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
  path,
}: {
  node: PermissionCatalogNode;
  depth: number;
  selected: ReadonlySet<string>;
  onToggle: (codes: string[], next: boolean) => void;
  expanded: ReadonlySet<string>;
  onToggleExpand: (path: string) => void;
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
            size="smaller"
            look="ghost"
            variant="neutral"
            className="w-6 h-6 px-0"
            aria-label={title}
            aria-expanded={isExpanded}
            onClick={() => onToggleExpand(path)}
            leading={isExpanded ? <CaretDownIcon /> : <CaretRightIcon />}
          />
        ) : (
          <span className="w-6 shrink-0" aria-hidden="true" />
        )}
        <Checkbox
          checked={allSelected}
          indeterminate={!allSelected && someSelected}
          onChange={(event) => onToggle(codes, event.target.checked)}
          label={
            <span className="flex flex-wrap items-center gap-tight text-sm">
              <span>{title}</span>
              {node.code && (
                <code className="rounded-small bg-neutral-surface-inset px-tightest text-xs text-neutral-content-subtle">
                  {node.code}
                </code>
              )}
            </span>
          }
          data-testid={`mzs-perm-${node.code ?? path}`}
        />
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
  const toast = useToast();
  const errorMessage = useErrorMessage();
  const save = useSaveRolePermissions();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [expanded, setExpanded] = useState<Set<string>>(new Set(["0", "1", "1-0", "2", "2-0", "3", "3-0", "4", "5"]));

  useEffect(() => {
    setSelected(new Set(role?.permission_codes ?? []));
  }, [role]);

  const onToggle = (codes: string[], next: boolean) => {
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
    if (!role) return;
    try {
      await save.mutateAsync({ id: role.id, version: role.version, codes: [...selected] });
      toast?.show({ message: t("system.roles.permissionsSaved", { name: role.name }), type: ToastType.info });
      onOpenChange(false);
    } catch (error) {
      toast?.show({ message: errorMessage(error), type: ToastType.error });
    }
  };

  return (
    <Drawer
      open={open}
      onOpenChange={onOpenChange}
      title={role ? t("system.roles.permissionsTitle", { name: role.name }) : ""}
      description={t("system.roles.permissionsHint")}
      contentClassName="w-[560px] max-w-full sm:max-w-[90vw]"
      footer={
        <div className="flex items-center justify-between gap-tight w-full">
          <span className="text-sm text-neutral-content-subtle">
            {t("system.roles.permissionsCount", { n: count })}
          </span>
          <div className="flex items-center gap-tight">
            <Button look="outlined" variant="neutral" onClick={() => onOpenChange(false)}>
              {t("common.cancel")}
            </Button>
            <Button onClick={submit} waiting={save.isPending} data-testid="mzs-perm-save">
              {t("common.save")}
            </Button>
          </div>
        </div>
      }
      data-testid="mzs-permissions-drawer"
    >
      <div className="flex flex-col px-wide py-normal">
        {PERMISSION_CATALOG.map((node, index) => (
          <PermissionNode
            key={String(index)}
            node={node}
            depth={0}
            selected={selected}
            onToggle={onToggle}
            expanded={expanded}
            onToggleExpand={onToggleExpand}
            path={String(index)}
          />
        ))}
      </div>
    </Drawer>
  );
};
