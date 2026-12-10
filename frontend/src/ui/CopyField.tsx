import { useState } from "react";

import { t } from "../i18n";
import { Button } from "./Button";

/** A read-only value with a copy button, for things handed to another person. */
export function CopyField({ id, label, value }: { id: string; label: string; value: string }) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
    } catch {
      // Clipboard access can be refused; the value stays selectable in the field.
      setCopied(false);
    }
  }

  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-semibold text-ink">
        {label}
      </label>
      <div className="flex flex-wrap gap-2">
        <input
          id={id}
          readOnly
          dir="ltr"
          value={value}
          onFocus={(event) => event.target.select()}
          // Width 0 grown by flex-1, as in MoneyField: the default twenty characters would
          // widen a phone page.
          className="block min-h-11 w-0 min-w-0 flex-1 rounded-field border border-field-border bg-surface px-3 text-field text-ink"
        />
        <Button variant="secondary" onClick={() => void copy()}>
          {copied ? t("common.copied") : t("common.copy")}
        </Button>
      </div>
    </div>
  );
}
