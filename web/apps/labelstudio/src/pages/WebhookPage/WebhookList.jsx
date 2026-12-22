import { ArrowSquareOutIcon, PencilSimpleIcon, WebhooksLogoIcon, XIcon } from "@humansignal/icons";
import { Button, Card, ConfirmDialog, EmptyState, Typography, Toggle } from "@humansignal/ui";
import clsx from "clsx";
import { format } from "date-fns";
import { useCallback, useState } from "react";
import { useAPI } from "../../providers/ApiProvider";
import { ABILITY, useAuth } from "@humansignal/core/providers/AuthProvider";
import { useSettingsCopy } from "../Settings/settingsCopy";

const WebhookListItem = ({ webhook, onSelectActive, onActiveChange, onDelete, canChangeWebhooks }) => {
  const copy = useSettingsCopy();
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);

  return (
    <li
      className={clsx(
        "flex justify-between items-center p-tight text-base border border-neutral-border rounded-lg group",
        canChangeWebhooks && "hover:bg-neutral-surface",
      )}
    >
      <div>
        <div className="flex items-center">
          <div>
            <Toggle
              name={String(webhook.id)}
              checked={webhook.is_active}
              aria-label={copy("Webhook is active", "Webhook 已启用")}
              onChange={onActiveChange}
              disabled={!canChangeWebhooks}
            />
          </div>
          <div
            className={clsx(
              "max-w-[370px] overflow-hidden text-ellipsis font-medium ml-tight",
              canChangeWebhooks && "cursor-pointer",
            )}
            onClick={canChangeWebhooks ? () => onSelectActive(webhook.id) : undefined}
          >
            {webhook.url}
          </div>
        </div>
        <div className="text-neutral-content-subtler text-sm mt-tighter">
          {copy("Created", "创建于")} {format(new Date(webhook.created_at), "dd MMM yyyy, HH:mm")}
        </div>
      </div>
      {canChangeWebhooks && (
        <div className="hidden group-hover:flex gap-tight">
          <Button
            variant="primary"
            look="outlined"
            onClick={() => onSelectActive(webhook.id)}
            icon={<PencilSimpleIcon size={16} weight="bold" />}
          >
            {copy("Edit", "编辑")}
          </Button>
          <Button
            variant="negative"
            look="outlined"
            onClick={() => setConfirmDeleteOpen(true)}
            icon={<XIcon size={16} weight="bold" />}
          >
            {copy("Delete", "删除")}
          </Button>
        </div>
      )}
      <ConfirmDialog
        open={confirmDeleteOpen}
        onOpenChange={setConfirmDeleteOpen}
        title={copy("Delete", "删除")}
        okText={copy("Delete Webhook", "删除 Webhook")}
        buttonLook="negative"
        onOk={onDelete}
        dataTestId="webhook-delete-modal"
      >
        {copy(
          "Are you sure you want to delete the webhook? This action cannot be undone.",
          "确定删除此 Webhook 吗？此操作无法撤销。",
        )}
      </ConfirmDialog>
    </li>
  );
};

const WebhookList = ({ onSelectActive, onAddWebhook, webhooks, fetchWebhooks }) => {
  const copy = useSettingsCopy();
  const addWebhook = copy("Add Webhook", "添加 Webhook");
  const api = useAPI();
  const { permissions } = useAuth();
  const canChangeWebhooks = permissions.can(ABILITY.can_change_webhooks);

  if (webhooks === null) return <></>;

  const onActiveChange = useCallback(async (event) => {
    const value = event.target.checked;

    await api.callApi("updateWebhook", {
      params: {
        pk: event.target.name,
      },
      body: {
        is_active: value,
      },
    });
    await fetchWebhooks();
  }, []);

  return (
    <>
      <header className="mb-base">
        <Typography variant="headline" size="medium" className="mb-tight">
          {copy("Webhooks", "Webhook")}{" "}
        </Typography>
        {webhooks.length > 0 && (
          <Typography size="small" className="text-neutral-content-subtler">
            {copy(
              "Setup integrations that subscribe to certain events using Webhooks. When an event is triggered, app name sends an HTTP POST request to the configured webhook URL.",
              "通过 Webhook 订阅指定事件。事件触发时，迈智数会向配置的 Webhook URL 发送 HTTP POST 请求。",
            )}
          </Typography>
        )}
      </header>
      <div className="w-full">
        {webhooks.length === 0 ? (
          <Card size="compact" title="" className="bg-primary-background border-primary-border-subtler p-base">
            <EmptyState
              size="medium"
              variant="primary"
              icon={<WebhooksLogoIcon weight="bold" />}
              title={copy("Add your first webhook", "添加第一个 Webhook")}
              description={copy(
                "Set up webhooks to subscribe to events. When an event is triggered, 迈智数 sends an HTTP POST request to the configured webhook URL.",
                "设置 Webhook 以订阅事件。事件触发时，迈智数会向配置的 Webhook URL 发送 HTTP POST 请求。",
              )}
              actions={
                canChangeWebhooks ? (
                  <Button variant="primary" look="filled" onClick={onAddWebhook}>
                    {addWebhook}
                  </Button>
                ) : (
                  <Typography variant="body" size="small">
                    {copy("Contact your administrator to create Webhooks", "请联系管理员创建 Webhook")}
                  </Typography>
                )
              }
              footer={
                !window.APP_SETTINGS.whitelabel_is_active && (
                  <Typography variant="label" size="small" className="text-primary-link">
                    <a
                      href="https://docs.humansignal.com/guide/webhooks.html"
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-tighter hover:underline"
                      aria-label={copy(
                        "Learn more about webhooks (opens in new window)",
                        "了解 Webhook（在新窗口打开）",
                      )}
                    >
                      {copy("Learn more", "了解更多")}
                      <ArrowSquareOutIcon size={16} weight="bold" />
                    </a>
                  </Typography>
                )
              }
            />
          </Card>
        ) : (
          <ul className="space-y-base mt-wide">
            {webhooks.map((obj) => (
              <WebhookListItem
                key={obj.id}
                webhook={obj}
                onSelectActive={onSelectActive}
                onActiveChange={onActiveChange}
                onDelete={async () => {
                  await api.callApi("deleteWebhook", {
                    params: { pk: obj.id },
                  });
                  await fetchWebhooks();
                }}
                canChangeWebhooks={canChangeWebhooks}
              />
            ))}
          </ul>
        )}
      </div>
      {webhooks.length > 0 && canChangeWebhooks && (
        <div className="flex justify-end w-full mt-base">
          <Button variant="primary" look="filled" onClick={onAddWebhook}>
            {addWebhook}
          </Button>
        </div>
      )}
    </>
  );
};

export default WebhookList;
