interface BrandMarkProps {
  className?: string;
}

/**
 * The YolLab mark: a resume page with a folded corner and a "Y" cut out of it.
 * Decorative — the surrounding link carries the accessible name.
 *
 * Colours are presentation attributes so the mark is always the brand orange;
 * a stylesheet can recolour it through `.brand-mark-letter` / `.brand-mark-fold`
 * (the admin shell does). The viewBox is cropped to the page, a 5:6 box.
 * Geometry source of truth: scripts/brand/render-brand-assets.mjs.
 */
export default function BrandMark({ className }: BrandMarkProps) {
  return (
    <svg className={className} viewBox="12 8 40 48" aria-hidden="true" focusable="false">
      <path
        className="brand-mark-letter"
        fill="#f97316"
        fillRule="evenodd"
        d="M18 10H41L50 19V50C50 52.21 48.21 54 46 54H18C15.79 54 14 52.21 14 50V14C14 11.79 15.79 10 18 10ZM19 21H28L32 29L36 21H45L36.5 38V49H27.5V38Z"
      />
      <path className="brand-mark-fold" fill="#c2410c" d="M41 10V19H50Z" />
    </svg>
  );
}
