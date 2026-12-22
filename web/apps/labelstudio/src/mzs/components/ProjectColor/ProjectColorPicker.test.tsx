import { act, fireEvent, render, screen } from "@testing-library/react";
import { getLocale, setLocale } from "../../i18n";
import { getThemePreference, setThemePreference } from "../../theme";
import {
  getProjectColorCheckTone,
  normalizeProjectColor,
  ProjectColorDot,
  ProjectColorPicker,
  PROJECT_COLOR_PRESETS,
} from "./ProjectColorPicker";

const originalLocale = getLocale();
const originalTheme = getThemePreference();
const originalMatchMedia = window.matchMedia;

const installSystemThemeMock = (initialDark: boolean) => {
  let matches = initialDark;
  const listeners = new Set<(event: MediaQueryListEvent) => void>();
  const media = {
    get matches() {
      return matches;
    },
    media: "(prefers-color-scheme: dark)",
    onchange: null,
    addEventListener: mock((_type: string, listener: (event: MediaQueryListEvent) => void) => {
      listeners.add(listener);
    }),
    removeEventListener: mock((_type: string, listener: (event: MediaQueryListEvent) => void) => {
      listeners.delete(listener);
    }),
    addListener: mock(),
    removeListener: mock(),
    dispatchEvent: mock(),
  } as unknown as MediaQueryList;

  window.matchMedia = ((query: string) =>
    query === "(prefers-color-scheme: dark)"
      ? media
      : ({
          matches: false,
          media: query,
          onchange: null,
          addEventListener: mock(),
          removeEventListener: mock(),
          addListener: mock(),
          removeListener: mock(),
          dispatchEvent: mock(),
        } as unknown as MediaQueryList)) as typeof window.matchMedia;

  return {
    setDark(next: boolean) {
      matches = next;
      for (const listener of listeners) listener({ matches: next, media } as MediaQueryListEvent);
    },
  };
};

const luminance = (hex: string) => {
  const base = hex.slice(0, 7);
  const channels = [1, 3, 5].map((index) => {
    const channel = Number.parseInt(base.slice(index, index + 2), 16) / 255;
    return channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
};

const contrast = (a: string, b: string) => {
  const la = luminance(a);
  const lb = luminance(b);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
};

describe("ProjectColorPicker", () => {
  beforeEach(() => {
    setLocale("zh-CN");
  });

  afterEach(() => {
    setLocale(originalLocale);
    window.matchMedia = originalMatchMedia;
    setThemePreference(originalTheme);
  });

  it("renders eight native radios in one named group instead of raw buttons", () => {
    render(<ProjectColorPicker value="#FF750F" onChange={() => {}} aria-label="项目颜色" />);

    const radios = screen.getAllByRole("radio") as HTMLInputElement[];
    expect(radios).toHaveLength(8);
    expect(radios.every((radio) => radio.type === "radio")).toBe(true);
    expect(new Set(radios.map((radio) => radio.name)).size).toBe(1);
    expect(screen.getByRole("radiogroup", { name: "项目颜色" })).toBeTruthy();
    expect(screen.getByRole("radiogroup", { name: "项目颜色" }).querySelectorAll("button")).toHaveLength(0);

    const orange = radios.find((radio) => radio.getAttribute("aria-label") === "橙色");
    expect(orange?.checked).toBe(true);
    expect(radios.filter((radio) => radio.checked)).toHaveLength(1);
  });

  it("reports preset and custom colour changes", () => {
    const onChange = mock();
    render(<ProjectColorPicker value="#FF750F" onChange={onChange} aria-label="项目颜色" />);

    fireEvent.click(screen.getByRole("radio", { name: "绿色" }));
    expect(onChange).toHaveBeenLastCalledWith("#9AC422");

    fireEvent.change(screen.getByLabelText("自定义颜色"), { target: { value: "#123456" } });
    expect(onChange).toHaveBeenLastCalledWith("#123456");
  });

  it("applies the displayed custom colour when the native input emits no change", () => {
    const onChange = mock();
    const { rerender } = render(<ProjectColorPicker value={null} onChange={onChange} aria-label="项目颜色" />);

    expect(screen.getByLabelText("自定义颜色")).toHaveValue("#ffffff");
    fireEvent.click(screen.getByTestId("mzs-project-color-custom-apply"));
    expect(onChange).toHaveBeenLastCalledWith("#FFFFFF");

    rerender(<ProjectColorPicker value="#FF750F80" onChange={onChange} aria-label="项目颜色" />);
    expect(screen.getByLabelText("自定义颜色")).toHaveValue("#ff750f");
    fireEvent.click(screen.getByTestId("mzs-project-color-custom-apply"));
    expect(onChange).toHaveBeenLastCalledWith("#FF750F");
  });

  it("composites alpha over the active theme surface before choosing the check tone", () => {
    expect(getProjectColorCheckTone("#FF750F80", [249, 248, 246])).toBe("dark");
    expect(getProjectColorCheckTone("#FF750F80", [30, 29, 26])).toBe("light");
    expect(getProjectColorCheckTone("#1F1F1F80", [249, 248, 246])).toBe("dark");
    expect(getProjectColorCheckTone("#1F1F1F80", [30, 29, 26])).toBe("light");

    setThemePreference("light");
    const { rerender } = render(<ProjectColorPicker value="#FF750F80" onChange={() => {}} aria-label="项目颜色" />);
    const custom = () => screen.getByTestId("mzs-project-color-custom").querySelector("span");
    expect(custom()?.getAttribute("data-tone")).toBe("dark");

    setThemePreference("dark");
    rerender(<ProjectColorPicker value="#FF750F80" onChange={() => {}} aria-label="项目颜色" />);
    expect(custom()?.getAttribute("data-tone")).toBe("light");
  });

  it("flips the check tone when the system colour scheme changes under a mounted picker", async () => {
    const system = installSystemThemeMock(false);
    setThemePreference("system");
    render(<ProjectColorPicker value="#FF750F80" onChange={() => {}} aria-label="项目颜色" />);

    const customDot = () => screen.getByTestId("mzs-project-color-custom").querySelector("span");
    expect(customDot()?.getAttribute("data-tone")).toBe("dark");

    await act(async () => {
      system.setDark(true);
    });

    expect(customDot()?.getAttribute("data-tone")).toBe("light");
  });

  it("shows non-preset six- and eight-digit values as the current custom colour", () => {
    const { rerender } = render(<ProjectColorPicker value="#FFFFFF" onChange={() => {}} aria-label="项目颜色" />);

    expect(screen.getByRole("radio", { name: "白色" })).not.toBeChecked();
    let custom = screen.getByTestId("mzs-project-color-custom");
    expect(custom.getAttribute("data-checked")).not.toBeNull();
    expect(custom.getAttribute("data-color")).toBe("#FFFFFF");
    expect(custom.querySelector("svg")).not.toBeNull();

    rerender(<ProjectColorPicker value="#ff750f80" onChange={() => {}} aria-label="项目颜色" />);
    custom = screen.getByTestId("mzs-project-color-custom");
    expect(custom.getAttribute("data-color")).toBe("#FF750F80");
    expect(screen.getByRole("radio", { name: "橙色" })).not.toBeChecked();
  });

  it("normalizes existing six- and eight-digit hex colours without rejecting alpha", () => {
    expect(normalizeProjectColor(" #ff750f ")).toBe("#FF750F");
    expect(normalizeProjectColor("#ff750f80")).toBe("#FF750F80");
    expect(normalizeProjectColor("#FFF")).toBeNull();
    expect(normalizeProjectColor("red")).toBeNull();
    expect(normalizeProjectColor(null)).toBeNull();
  });

  it("keeps eight-digit hex on list dots and falls back only for invalid values", () => {
    const { rerender } = render(<ProjectColorDot color="#FF750F80" />);
    const dot = screen.getByTestId("mzs-project-color-dot");
    expect(dot.getAttribute("data-color")).toBe("#FF750F80");
    expect((dot as HTMLElement).style.getPropertyValue("--swatch")).toBe("#FF750F80");

    rerender(<ProjectColorDot color="#12345" />);
    expect(screen.getByTestId("mzs-project-color-dot").getAttribute("data-color")).toBe("#D9D9D9");
  });

  it("uses the higher-contrast check foreground for every preset and clears 3:1", () => {
    render(<ProjectColorPicker value={null} onChange={() => {}} aria-label="项目颜色" />);
    const radios = screen.getAllByRole("radio") as HTMLInputElement[];
    const foreground = { dark: "#1F1F1F", light: "#FFFFFF" } as const;

    for (const preset of PROJECT_COLOR_PRESETS) {
      const radio = radios.find((item) => item.value === preset.value);
      expect(radio).toBeTruthy();
      const dot = radio?.closest("label")?.querySelector("span");
      expect(dot).not.toBeNull();
      const tone = dot?.getAttribute("data-tone") as "dark" | "light";
      const chosen = foreground[tone];
      const other = tone === "dark" ? foreground.light : foreground.dark;
      const ratio = contrast(preset.value, chosen);
      expect(ratio).toBeGreaterThanOrEqual(3);
      expect(ratio).toBeGreaterThanOrEqual(contrast(preset.value, other));
    }
  });

  it("disables every preset, the custom colour input and the apply action", () => {
    render(<ProjectColorPicker value="#FF750F" onChange={() => {}} disabled aria-label="项目颜色" />);
    for (const radio of screen.getAllByRole("radio")) expect(radio).toBeDisabled();
    expect(screen.getByLabelText("自定义颜色")).toBeDisabled();
    expect(screen.getByTestId("mzs-project-color-custom-apply")).toBeDisabled();
  });
});
