import { type ReactNode, useId } from "react";
import { ExclamationCircleOutlined } from "ant-design-icons5";
import { Drawer, type DrawerProps, Form, type FormProps, Modal, type ModalProps, Typography } from "antd5";
import styles from "./layout.module.css";

export type FormModalProps<Values> = Pick<ModalProps, "cancelText" | "okText" | "width"> & {
  open: boolean;
  title: string;
  loading?: boolean;
  disabled?: boolean;
  onCancel: () => void;
  onSubmit: (values: Values) => void;
  formProps?: Omit<FormProps<Values>, "children" | "onFinish">;
  children: ReactNode;
};

export function FormModal<Values>({
  open,
  title,
  onCancel,
  onSubmit,
  loading = false,
  disabled = false,
  formProps,
  children,
  ...modalProps
}: FormModalProps<Values>) {
  const formId = useId();
  const id = formProps?.id ?? `mzs-form-${formId.replace(/[^\w-]/g, "")}`;
  const blocked = disabled || loading;

  return (
    <Modal
      {...modalProps}
      open={open}
      title={title}
      onCancel={loading ? undefined : onCancel}
      confirmLoading={loading}
      okButtonProps={{ disabled: blocked, htmlType: "submit", form: id }}
      cancelButtonProps={{ disabled: loading }}
      closable={!loading}
      keyboard={!loading}
      maskClosable={false}
    >
      <Form<Values>
        layout="vertical"
        aria-label={title}
        {...formProps}
        id={id}
        disabled={loading || formProps?.disabled}
        onFinish={(values) => {
          if (!blocked) onSubmit(values);
        }}
      >
        {children}
      </Form>
    </Modal>
  );
}

export interface DangerConfirmProps {
  open: boolean;
  title: ReactNode;
  children?: ReactNode;
  confirmText: ReactNode;
  cancelText?: ReactNode;
  disabled?: boolean;
  loading?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

export function DangerConfirm({
  open,
  title,
  children,
  confirmText,
  cancelText,
  disabled = false,
  loading = false,
  onConfirm,
  onCancel,
}: DangerConfirmProps) {
  const blocked = disabled || loading;

  return (
    <Modal
      open={open}
      title={
        <span className={styles.dialogTitle}>
          <Typography.Text type="danger" aria-hidden="true">
            <ExclamationCircleOutlined />
          </Typography.Text>
          {title}
        </span>
      }
      okText={confirmText}
      cancelText={cancelText}
      okButtonProps={{ danger: true, disabled: blocked }}
      cancelButtonProps={{ disabled: loading, autoFocus: true }}
      confirmLoading={loading}
      onOk={() => {
        if (!blocked) onConfirm();
      }}
      onCancel={loading ? undefined : onCancel}
      closable={!loading}
      keyboard={!loading}
      maskClosable={false}
    >
      {children}
    </Modal>
  );
}

export type PageDrawerProps = Omit<DrawerProps, "open" | "onClose" | "title"> & {
  open: boolean;
  onClose: NonNullable<DrawerProps["onClose"]>;
  title: NonNullable<DrawerProps["title"]>;
};

export function PageDrawer({ placement = "right", maskClosable = false, ...props }: PageDrawerProps) {
  return <Drawer placement={placement} maskClosable={maskClosable} {...props} />;
}
