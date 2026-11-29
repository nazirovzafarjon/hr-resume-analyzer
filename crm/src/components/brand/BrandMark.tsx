interface BrandMarkProps {
  className?: string;
}

/**
 * The Resume Analyzer mark: an "R" whose top-right corner is folded like a
 * page. Decorative — the surrounding link carries the accessible name.
 *
 * Colours are presentation attributes so the mark is always the brand orange;
 * a stylesheet can recolour it through `.brand-mark-letter` / `.brand-mark-fold`
 * (the admin shell does). The viewBox is cropped to the letter, a 5:6 box.
 * Geometry source of truth: scripts/brand/render-brand-assets.mjs.
 */
export default function BrandMark({ className }: BrandMarkProps) {
  return (
    <svg className={className} viewBox="12 8 40 48" aria-hidden="true" focusable="false">
      <path
        className="brand-mark-letter"
        fill="#f97316"
        fillRule="evenodd"
        d="M14 10H40L48 18V26C48 31.2 44.7 35 40.3 35.8L50 54H38.8L29.9 36.4H24V54H14ZM24 19H35.5C37.4 19 39 20.6 39 22.5V23.5C39 25.4 37.4 27 35.5 27H24Z"
      />
      <path className="brand-mark-fold" fill="#c2410c" d="M40 10V18H48Z" />
    </svg>
  );
}
