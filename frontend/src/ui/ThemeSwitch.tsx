import { Coffee, Moon, MonitorSmartphone, Sun, type LucideIcon } from "lucide-react";
import { useState } from "react";

import { readStoredPreference, THEME_PREFERENCES, type ThemePreference } from "../design/theme";
import { t, type MessageKey } from "../i18n";
import { chooseTheme } from "./ThemeToggle";

const LABELS: Record<ThemePreference, MessageKey> = {
  system: "theme.system",
  light: "theme.light",
  dark: "theme.dark",
  warm: "theme.warm",
};

const ICONS: Record<ThemePreference, LucideIcon> = {
  system: MonitorSmartphone,
  light: Sun,
  dark: Moon,
  warm: Coffee,
};

export function ThemeSwitch() {
  const [preference, setPreference] = useState<ThemePreference>(readStoredPreference);

  function choose(next: ThemePreference) {
    setPreference(next);
    chooseTheme(next);
  }

  return (
    <fieldset className="m-0 border-0 p-0">
      <legend className="mb-2 p-0 text-sm text-muted">{t("theme.label")}</legend>
      {/* Four in a row, each an icon over its name: the name stays the radio's label. */}
      <div className="grid grid-cols-4 gap-2">
        {THEME_PREFERENCES.map((option) => {
          const Icon = ICONS[option];
          return (
            <label
              key={option}
              className="relative grid min-h-16 cursor-pointer justify-items-center gap-1 rounded-control border border-field-border bg-surface px-1 py-2 text-center text-sm has-checked:border-2 has-checked:border-primary has-checked:bg-info-bg has-checked:font-semibold has-checked:text-link has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-focus"
            >
              <input
                type="radio"
                name="theme"
                value={option}
                checked={preference === option}
                onChange={() => choose(option)}
                // Over the whole tile and transparent: the tile is what is seen and clicked.
                className="absolute inset-0 m-0 cursor-pointer opacity-0"
              />
              <Icon aria-hidden className="size-6" strokeWidth={1.75} />
              {t(LABELS[option])}
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}
