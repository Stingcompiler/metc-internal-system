import { useId } from "react";

/** The shield's outline, shared by its clip and its white edge. */
const EDGE = "M25 17H1136V480C1136 925 911 1105 580 1255C250 1105 25 925 25 480Z";

/**
 * The college's shield: the letters METC on grey, over a white chevron and two blues. Drawn
 * from the brand tokens, which are the same in every theme. It is decoration beside the
 * college's written name unless it is given a name of its own.
 */
export function Shield({ className = "", label }: { className?: string; label?: string }) {
  const clip = useId();
  return (
    <svg
      viewBox="20 12 1122 1248"
      // Its own size, in the viewBox's proportions, for a page whose stylesheet did not
      // arrive: without it an SVG fills the window. Every class that sizes it wins over these.
      width="187"
      height="208"
      className={className}
      {...(label ? { role: "img", "aria-label": label } : { "aria-hidden": true })}
      data-shield=""
    >
      <defs>
        <clipPath id={clip}>
          <path d={EDGE} />
        </clipPath>
      </defs>
      <g clipPath={`url(#${clip})`}>
        <rect width="1162" height="1280" fill="var(--brand-grey)" />
        <path d="M0 822L580 537L1162 822V1280H0Z" fill="var(--on-brand)" />
        <path d="M0 854L580 569V1280H0Z" fill="var(--brand-blue)" />
        <path d="M1162 854L580 569V1280H1162Z" fill="var(--brand-blue-deep)" />
      </g>
      <path d={EDGE} fill="none" stroke="var(--on-brand)" strokeWidth="5" />
      <g fill="var(--brand-red)">
        <path d="M307 88H376L422 190L468 88H539V286H488V150L445 237H400L357 150V286H307Z" />
        <path d="M683 88H839V123H739V163H826V199H739V250H839V286H683Z" />
        <path d="M311 372H498V411H432V575H377V411H311Z" />
        <path d="M839 391C820 375 780 369 742 369C687.3 369 643 416.2 643 474.5C643 532.8 687.3 580 742 580C780 580 820 574 839 557V511C820 530 795 540 765 540C733.5 540 708 510.5 708 474C708 437.5 733.5 408 765 408C795 408 820 418 839 438Z" />
      </g>
    </svg>
  );
}

/**
 * The corner of the college's banner: a white edge over two blues, rising to a peak, as the
 * shield's lower half. Decoration only.
 */
export function BannerCorner({ className = "" }: { className?: string }) {
  return (
    <svg viewBox="0 0 500 220" preserveAspectRatio="xMinYMax meet" className={className} aria-hidden>
      <path d="M0 132L160 52L496 220H0Z" fill="var(--on-brand)" />
      <path d="M0 152L160 72V220H0Z" fill="var(--brand-blue)" />
      <path d="M160 72L456 220H160Z" fill="var(--brand-blue-deep)" />
    </svg>
  );
}
