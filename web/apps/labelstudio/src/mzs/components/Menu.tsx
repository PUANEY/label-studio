/**
 * 既有 `components/Menu`（JSX）的类型化门面，供 mzs 的 TSX 使用。
 * 运行时仍是同一个组件，只补齐 Menu.Item / Menu.Divider / Menu.Spacer 的类型。
 */

import type { ComponentType, ReactNode } from "react";
import { Menu as MenuBase } from "../../components/Menu/Menu";

export interface MenuItemProps {
  children?: ReactNode;
  label?: ReactNode;
  icon?: ReactNode;
  to?: string;
  href?: string;
  className?: string;
  exact?: boolean;
  active?: boolean;
  isDangerous?: boolean;
  onClick?: (event: unknown) => void;
  onKeyDown?: (event: never) => void;
  role?: string;
  tabIndex?: number;
  "aria-haspopup"?: string;
  "aria-expanded"?: boolean;
  "data-testid"?: string;
}

interface MenuComponent {
  (props: { children?: ReactNode; className?: string; size?: string; closeDropdownOnItemClick?: boolean }): JSX.Element;
  Item: ComponentType<MenuItemProps>;
  Divider: ComponentType;
  Spacer: ComponentType;
}

export const Menu = MenuBase as unknown as MenuComponent;
