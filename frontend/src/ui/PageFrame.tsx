import type { ReactNode } from "react";

import { t } from "../i18n";
import { BannerCorner, Shield } from "./Shield";

/**
 * The frame around the pages that work without a session, drawn as the college's banner:
 * its navy, its shield, its name in Arabic and English. On a phone the banner is a band
 * above the form; on a tablet a taller band, and the form sits in the middle of the space
 * under it. On a wide screen the banner is a panel that fills its side of the screen, with
 * the banner's blue corner at its foot, and the form sits in the middle of the other side.
 */
export function PageFrame({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="min-h-screen bg-canvas text-ink tablet:flex tablet:flex-col wide:grid wide:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
      <header className="relative flex items-center gap-3 overflow-hidden bg-brand-navy px-4 py-4 text-on-brand tablet:gap-5 tablet:px-8 tablet:py-6 wide:flex-col wide:items-center wide:justify-center wide:gap-6 wide:px-14 wide:pb-48 wide:pt-12 wide:text-center">
        <Shield className="h-12 w-auto shrink-0 tablet:h-20 wide:h-40" />
        <div className="grid gap-1">
          <p className="m-0 text-lg font-bold leading-snug tablet:text-xl wide:text-3xl">
            {t("app.name")}
          </p>
          <p lang="en" dir="ltr" className="m-0 text-sm text-on-brand/85 tablet:text-base wide:text-lg">
            {t("app.nameEn")}
          </p>
        </div>
        <p className="m-0 hidden max-w-sm text-base leading-relaxed text-on-brand/85 wide:block">
          {t("app.description")}
        </p>
        <BannerCorner className="pointer-events-none absolute bottom-0 end-0 hidden w-96 wide:block" />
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
