import { GraduationCap } from "lucide-react";
import type { ReactNode } from "react";

import { t } from "../i18n";

/**
 * The frame around the pages that work without a session. On a phone the college's name is
 * a band above the form; on a tablet the band carries the emblem, and the form sits in the
 * middle of the space under it. On a wide screen the name is a panel that fills its side
 * of the screen, and the form sits in the middle of the other side, so the page is not a
 * narrow column beside an empty half.
 */
export function PageFrame({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="min-h-screen bg-canvas text-ink tablet:flex tablet:flex-col wide:grid wide:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
      <header className="bg-sidebar px-4 py-4 text-sidebar-text tablet:flex tablet:items-center tablet:gap-4 tablet:px-8 tablet:py-6 wide:flex-col wide:items-start wide:justify-center wide:gap-6 wide:px-14 wide:py-12">
        <span className="hidden size-12 shrink-0 place-items-center rounded-control bg-accent text-sidebar tablet:grid wide:size-14">
          <GraduationCap aria-hidden className="size-7 wide:size-8" strokeWidth={1.75} />
        </span>
        <div>
          <p className="m-0 text-lg font-bold text-on-sidebar-active tablet:text-xl wide:text-2xl wide:leading-snug">
            {t("app.name")}
          </p>
          <p className="m-0 text-sm wide:hidden">{t("app.subtitle")}</p>
        </div>
        <span aria-hidden className="hidden h-1 w-12 rounded-pill bg-accent wide:block" />
        <p className="m-0 hidden max-w-sm text-base leading-relaxed wide:block">{t("app.description")}</p>
      </header>
      <main className="p-4 tablet:flex tablet:flex-1 tablet:items-center tablet:justify-center tablet:p-8 wide:p-12">
        <div className="mx-auto grid w-full max-w-md gap-4">
          <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{title}</h1>
          {children}
        </div>
      </main>
    </div>
  );
}
