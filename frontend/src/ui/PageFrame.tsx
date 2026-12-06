import type { ReactNode } from "react";

import { t } from "../i18n";
import { BannerCorner, Shield } from "./Shield";

/**
 * The frame around the pages that work without a session, drawn as the college's banner:
 * its navy, its shield, its name in Arabic and English. On a phone the banner is a band
 * above the form. On a tablet the band is taller, its shield and names in its middle and the
 * banner's blue corner at its foot, and the form sits in the middle of the space under it. On a wide screen the banner is a panel that fills its side of the screen and
 * stays while the other side scrolls: the shield and the names in the middle of what the
 * banner's blue corner leaves at its foot, both growing with the screen. The form sits in
 * the middle of the other side, and what the page puts at its foot (the server's state)
 * sits at the foot of that side, out of the form's way.
 */
export function PageFrame({
  title,
  lead,
  footer,
  children,
}: {
  title: string;
  /** One sentence under the title: what the page asks for. */
  lead?: string;
  /** What belongs at the foot of the page rather than in the form. */
  footer?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="min-h-screen bg-canvas text-ink tablet:flex tablet:flex-col wide:grid wide:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
      <header className="overflow-hidden bg-brand-navy text-on-brand tablet:grid wide:sticky wide:top-0 wide:h-screen wide:grid-rows-[1fr_auto] wide:self-start">
        <div className="flex items-center gap-3 px-4 py-4 tablet:flex-col tablet:justify-center tablet:gap-4 tablet:px-8 tablet:pb-2 tablet:pt-10 tablet:text-center wide:gap-5 wide:px-12 wide:pb-4 wide:pt-12">
          <Shield className="h-12 w-auto shrink-0 tablet:h-[min(11vh,7rem)] wide:h-[clamp(7rem,26vh,15rem)]" />
          <div className="grid gap-1 wide:gap-2">
            <p className="m-0 text-lg font-bold leading-snug tablet:text-xl wide:text-[clamp(1.75rem,2.5vw,2.5rem)]">
              {t("app.name")}
            </p>
            <p
              lang="en"
              dir="ltr"
              className="m-0 text-sm text-on-brand/85 tablet:text-base wide:text-[clamp(1.125rem,1.4vw,1.375rem)]"
            >
              {t("app.nameEn")}
            </p>
          </div>
          <span aria-hidden className="hidden h-1 w-14 rounded-full bg-accent wide:block" />
          <p className="m-0 hidden max-w-md text-balance text-base leading-relaxed text-on-brand/85 wide:block wide:text-lg">
            {t("app.description")}
          </p>
        </div>
        <BannerCorner className="pointer-events-none hidden h-[min(10vh,6rem)] w-full tablet:block wide:h-[min(30vh,22rem)]" />
      </header>
      <main className="flex flex-col gap-8 p-4 tablet:flex-1 tablet:p-8 wide:min-h-screen wide:px-12 wide:pb-8 wide:pt-12">
        <div className="mx-auto grid w-full max-w-md gap-5 tablet:my-auto">
          <div className="grid gap-1">
            <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{title}</h1>
            {lead && <p className="m-0 text-base text-muted">{lead}</p>}
          </div>
          {children}
        </div>
        {footer && (
          <footer className="mx-auto w-full max-w-md border-t border-line pt-4">{footer}</footer>
        )}
      </main>
    </div>
  );
}
