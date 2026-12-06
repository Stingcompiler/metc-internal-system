import { useState } from "react";

import {
  applyTheme,
  readStoredPreference,
  resolveTheme,
  storePreference,
  systemPrefersDark,
  THEME_PREFERENCES,
  type ThemePreference,
} from "../design/theme";
import { t, type MessageKey } from "../i18n";

const LABELS: Record<ThemePreference, MessageKey> = {
  system: "theme.system",
  light: "theme.light",
  dark: "theme.dark",
  warm: "theme.warm",
};

interface ThemeSwitchProps {
  /** Called after the theme is applied, so a signed-in user's choice can follow them. */
  onChoose?: (preference: ThemePreference) => void;
}

export function ThemeSwitch({ onChoose }: ThemeSwitchProps) {
  const [preference, setPreference] = useState<ThemePreference>(readStoredPreference);

  function choose(next: ThemePreference) {
    setPreference(next);
    storePreference(next);
    applyTheme(resolveTheme(next, systemPrefersDark()));
    onChoose?.(next);
  }

  return (
    <fieldset className="m-0 border-0 p-0">
      <legend className="mb-2 p-0 text-sm text-muted">{t("theme.label")}</legend>
      <div className="grid grid-cols-2 gap-2">
        {THEME_PREFERENCES.map((option) => (
          <label
            key={option}
            className="flex min-h-11 cursor-pointer items-center gap-2 rounded-control border border-field-border bg-surface px-3 text-base has-checked:border-primary has-checked:font-semibold"
          >
            <input
              type="radio"
              name="theme"
              value={option}
              checked={preference === option}
              onChange={() => choose(option)}
              className="accent-primary"
            />
            {t(LABELS[option])}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
