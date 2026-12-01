import type { ReactNode } from "react";

import { t } from "../i18n";

/** The frame around the pages that work without a session. */
export function PageFrame({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="min-h-screen bg-canvas text-ink">
      <header className="bg-sidebar px-4 py-4 text-sidebar-text">
        <p className="m-0 text-lg font-bold text-on-sidebar-active">{t("app.name")}</p>
        <p className="m-0 text-sm">{t("app.subtitle")}</p>
      </header>
      <main className="mx-auto grid max-w-md gap-4 p-4">
        <h1 className="m-0 text-xl font-bold text-heading">{title}</h1>
        {children}
      </main>
    </div>
  );
}
