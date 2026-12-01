import { describe, expect, it } from "vitest";

import {
  applyTheme,
  isThemePreference,
  readStoredPreference,
  resolveTheme,
  storePreference,
} from "./theme";

describe("theme preference", () => {
  it("follows the device when the preference is system", () => {
    expect(resolveTheme("system", false)).toBe("light");
    expect(resolveTheme("system", true)).toBe("dark");
  });

  it("keeps an explicit choice whatever the device prefers", () => {
    expect(resolveTheme("warm", true)).toBe("warm");
    expect(resolveTheme("light", true)).toBe("light");
    expect(resolveTheme("dark", false)).toBe("dark");
  });

  it("falls back to system when nothing valid is stored", () => {
    expect(readStoredPreference()).toBe("system");
    window.localStorage.setItem("metc.theme", "neon");
    expect(readStoredPreference()).toBe("system");
  });

  it("remembers the choice on this device", () => {
    storePreference("warm");
    expect(readStoredPreference()).toBe("warm");
  });

  it("recognises only the four known preferences", () => {
    expect(isThemePreference("warm")).toBe(true);
    expect(isThemePreference("sepia")).toBe(false);
    expect(isThemePreference(null)).toBe(false);
  });

  it("applies the theme on the document root", () => {
    applyTheme("dark");
    expect(document.documentElement.dataset.theme).toBe("dark");
  });
});
