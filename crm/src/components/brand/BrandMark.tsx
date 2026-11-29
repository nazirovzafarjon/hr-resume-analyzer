interface BrandMarkProps {
  className?: string;
}

/**
 * The SaraLab mark: an "S" whose top stroke ends in a folded page corner.
 * Decorative — the surrounding link carries the accessible name.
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
        d="M22 10H41L50 19H27C25.34 19 24 20.34 24 22V24.5C24 26.16 25.34 27.5 27 27.5H42C46.42 27.5 50 31.08 50 35.5V46C50 50.42 46.42 54 42 54H14V45H37C38.66 45 40 43.66 40 42V39.5C40 37.84 38.66 36.5 37 36.5H22C17.58 36.5 14 32.92 14 28.5V18C14 13.58 17.58 10 22 10Z"
      />
      <path className="brand-mark-fold" fill="#c2410c" d="M41 10V19H50Z" />
    </svg>
  );
}
