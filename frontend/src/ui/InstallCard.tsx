import { Download } from "lucide-react";
import { useState } from "react";

import { t } from "../i18n";
import { Button } from "./Button";
import { useInstall } from "./install";

/** The employee said not now: the card stays away on this device; the menu still offers it. */
const DISMISSED = "metc.installCardDismissed";

/**
 * Invites every employee to install the app, on the home page: one press where the browser
 * offers it, the steps where Apple asks for them by hand. Gone once installed.
 */
export function InstallCard() {
  const install = useInstall();
  const [dismissed, setDismissed] = useState(() => localStorage.getItem(DISMISSED) === "1");

  if (dismissed || (install.kind !== "offer" && install.kind !== "ios")) {
    return null;
  }
  return (
    <section aria-labelledby="install-title" className="grid content-start gap-3 card">
      <h2 id="install-title" className="m-0 flex items-center gap-2 text-lg font-bold text-heading">
        <Download aria-hidden className="size-5 shrink-0 text-primary" strokeWidth={1.75} />
        {t("install.title")}
      </h2>
      <p className="m-0 text-base">{t("install.hint")}</p>
      {install.kind === "offer" ? (
        <Button onClick={() => void install.install()}>{t("install.action")}</Button>
      ) : (
        <p className="m-0 text-base text-muted">{t("install.ios")}</p>
      )}
      <Button
        variant="secondary"
        onClick={() => {
          localStorage.setItem(DISMISSED, "1");
          setDismissed(true);
        }}
      >
        {t("install.later")}
      </Button>
    </section>
  );
}
