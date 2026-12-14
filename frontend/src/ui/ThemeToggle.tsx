import { Moon, Sun } from "lucide-react";
import { useSyncExternalStore } from "react";

import { api } from "../api/client";
import {
  applyTheme,
  resolveTheme,
  storePreference,
  systemPrefersDark,
  type ThemePreference,
} from "../design/theme";
import { t } from "../i18n";
import { Button } from "./Button";

/**
 * Applies a preference on this device at once, and keeps it with the account so it follows
 * the employee to other devices. A failure to save leaves the device's choice standing.
 */
export function chooseTheme(preference: ThemePreference): void {
  storePreference(preference);
  applyTheme(resolveTheme(preference, systemPrefersDark()));
  void api("/auth/me/theme/", { method: "PUT", body: { ui_theme: preference } }).catch(() => {});
}

/** Whether the page is drawn dark now, whoever set it: this button, the menu, or the session. */
function subscribe(changed: () => void) {
  const observer = new MutationObserver(changed);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  return () => observer.disconnect();
}
const isDark = () => document.documentElement.dataset.theme === "dark";

/**
 * Light or dark from the header, in one press. The icon is the mode the press leads to: a moon
 * while light (or warm), a sun while dark. The menu under the name keeps every choice.
 */
export function ThemeToggle() {
  const dark = useSyncExternalStore(subscribe, isDark);
  const label = t(dark ? "theme.toLight" : "theme.toDark");
  const Icon = dark ? Sun : Moon;
  return (
    <Button
      variant="secondary"
      className="shrink-0 px-3"
      title={label}
      aria-label={label}
      onClick={() => chooseTheme(dark ? "light" : "dark")}
    >
      <Icon aria-hidden className="size-5" strokeWidth={1.75} />
    </Button>
  );
}
