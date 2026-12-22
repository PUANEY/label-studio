import { Button, Checkbox, ConfigProvider, Input, Select } from "antd5";
import { useLayoutEffect, useState } from "react";
import { createPortal, flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import { MzsAntProvider } from "../mzs/ui/theme";

type NativeControl = HTMLInputElement | HTMLSelectElement | HTMLButtonElement;

type AuthControl = {
  native: NativeControl;
  mount: HTMLElement;
  label?: HTMLLabelElement;
};

function ReferralSelect({ native, label }: { native: HTMLSelectElement; label?: HTMLLabelElement }) {
  const [open, setOpen] = useState(false);
  const [id] = useState(native.id);
  const options = Array.from(native.options)
    .filter((option) => !option.disabled)
    .map((option) => ({ label: option.text, value: option.value }));

  return (
    <Select
      id={id}
      aria-label={label?.textContent ?? undefined}
      className="mzs-auth-referral"
      size="large"
      disabled={native.disabled}
      options={options}
      open={open}
      onOpenChange={setOpen}
      defaultValue={native.value || undefined}
      placeholder={native.querySelector<HTMLOptionElement>("option:disabled")?.text}
      onChange={(value) => {
        // Keep the native select as the successful form control and notify signup's existing listener.
        native.value = value;
        native.dispatchEvent(new Event("change", { bubbles: true }));
      }}
    />
  );
}

function renderControl({ native, label }: AuthControl) {
  const { id, name, disabled } = native;
  if (native instanceof HTMLButtonElement) {
    return (
      <Button
        type="primary"
        htmlType="submit"
        size="large"
        block
        id={id || undefined}
        name={name || undefined}
        value={native.value}
        disabled={disabled}
        aria-label={native.getAttribute("aria-label") ?? undefined}
      >
        {native.textContent}
      </Button>
    );
  }
  if (native instanceof HTMLSelectElement) {
    return <ReferralSelect native={native} label={label} />;
  }
  if (native.type === "checkbox") {
    return (
      <Checkbox id={id} name={name} value={native.value} defaultChecked={native.checked} disabled={disabled}>
        {label?.textContent}
      </Checkbox>
    );
  }
  return (
    <Input
      id={id}
      name={name}
      type={native.type}
      size="large"
      defaultValue={native.value}
      autoComplete={native.autocomplete || undefined}
      maxLength={native.maxLength < 0 ? undefined : native.maxLength}
      required={native.required}
      disabled={disabled}
    />
  );
}

function AuthIsland({ controls }: { controls: AuthControl[] }) {
  useLayoutEffect(() => {
    // Swap controls only after React commits. If mounting fails, the native form is still usable.
    const restore = controls.map(({ native, mount, label }) => {
      mount.hidden = false;
      if (native instanceof HTMLSelectElement) {
        const id = native.id;
        native.removeAttribute("id");
        native.hidden = true;
        return () => {
          native.hidden = false;
          native.id = id;
        };
      }
      native.remove();
      if (native instanceof HTMLInputElement && native.type === "checkbox") label?.remove();
      return () => {
        mount.after(native);
        if (native instanceof HTMLInputElement && native.type === "checkbox" && label) native.after(label);
      };
    });
    return () => {
      restore.forEach((restoreControl) => restoreControl());
      controls.forEach(({ mount }) => {
        mount.hidden = true;
      });
    };
  }, [controls]);

  return controls.map((control, index) => createPortal(renderControl(control), control.mount, String(index)));
}

const form = document.querySelector<HTMLFormElement>("form[data-mzs-auth]");
if (form && !form.contains(document.activeElement)) {
  const controls = Array.from(
    form.querySelectorAll<NativeControl>('input:not([type="hidden"]), select, button[type="submit"]'),
  ).map((native) => {
    const mount = document.createElement("div");
    mount.className = "mzs-auth-control";
    mount.hidden = true;
    native.before(mount);
    return { native, mount, label: native.labels?.[0] };
  });
  const locale = document.documentElement.lang === "en-US" ? "en-US" : "zh-CN";
  const nonce = document.querySelector<HTMLScriptElement>("#mzs-auth-entry")?.nonce;
  const root = createRoot(document.createElement("div"));
  flushSync(() => {
    root.render(
      <MzsAntProvider locale={locale}>
        <ConfigProvider csp={nonce ? { nonce } : undefined}>
          <AuthIsland controls={controls} />
        </ConfigProvider>
      </MzsAntProvider>,
    );
  });
  if (import.meta.hot) {
    import.meta.hot.dispose(() => {
      root.unmount();
      controls.forEach(({ mount }) => mount.remove());
    });
  }
}
