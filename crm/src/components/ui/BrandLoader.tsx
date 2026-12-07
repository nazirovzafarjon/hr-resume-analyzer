import { useEffect, useId, useState } from "react";
import {
  BRAND_MARK_FOLD_PATH,
  BRAND_MARK_PAGE_PATH,
  BRAND_MARK_VIEWBOX,
} from "../brand/BrandMark";
import { useLanguage } from "../../contexts/LanguageContext";

type BrandLoaderProps = {
  /** sm 24px · md 48px · lg 64px tall. */
  size?: "sm" | "md" | "lg";
  /** Visible caption under the mark (also its accessible name). */
  label?: string;
  /**
   * Inside a region that already announces itself (a role="status" card):
   * render the animation only, without a second live region.
   */
  decorative?: boolean;
  /** Fade in after a short delay, so a fast load never flashes the loader. */
  delayed?: boolean;
  /** After this many ms, add a calm "taking longer than usual" line. */
  slowAfterMs?: number;
  className?: string;
};

/**
 * The YolLab loader: the brand mark (a resume page with a "Y" cut out) with a
 * light beam sweeping down it, like the AI reading a CV. Used wherever the
 * user waits on a whole view: route chunks, sign-in hand-offs, AI analysis.
 * Inline placeholders keep using skeletons, which preserve the layout.
 *
 * Under prefers-reduced-motion the beam keeps sweeping, slower: a loader is
 * state, not decoration (see the reduced-motion block in index.css).
 */
export default function BrandLoader({
  size = "md",
  label,
  decorative = false,
  delayed = false,
  slowAfterMs = 0,
  className,
}: BrandLoaderProps) {
  const { t } = useLanguage();
  // useId() may contain characters that are awkward inside url(#…).
  const id = `brand-loader-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  const [slow, setSlow] = useState(false);

  useEffect(() => {
    if (slowAfterMs <= 0) return;
    const timer = window.setTimeout(() => setSlow(true), slowAfterMs);
    return () => window.clearTimeout(timer);
  }, [slowAfterMs]);

  const classes = [
    "brand-loader",
    `brand-loader--${size}`,
    delayed ? "brand-loader--delayed" : null,
    className,
  ]
    .filter(Boolean)
    .join(" ");

  const mark = (
    <svg className="brand-loader-mark" viewBox={BRAND_MARK_VIEWBOX} aria-hidden="true" focusable="false">
      <defs>
        <clipPath id={`${id}-clip`}>
          <path d={BRAND_MARK_PAGE_PATH} clipRule="evenodd" />
        </clipPath>
        <linearGradient id={`${id}-beam`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" className="brand-loader-stop-tail" />
          <stop offset="0.86" className="brand-loader-stop-body" />
          <stop offset="1" className="brand-loader-stop-edge" />
        </linearGradient>
      </defs>
      <path className="brand-loader-page" d={BRAND_MARK_PAGE_PATH} fillRule="evenodd" />
      <g clipPath={`url(#${id}-clip)`}>
        <rect className="brand-loader-beam" x="12" y="-16" width="40" height="24" fill={`url(#${id}-beam)`} />
      </g>
      <path className="brand-loader-fold" d={BRAND_MARK_FOLD_PATH} />
    </svg>
  );

  if (decorative) {
    return (
      <span className={classes} aria-hidden="true">
        {mark}
      </span>
    );
  }

  return (
    <div className={classes} role="status" aria-live="polite">
      {mark}
      <span className={label ? "brand-loader-label" : "sr-only"}>{label ?? t("loader.loading")}</span>
      {slow && <span className="brand-loader-hint">{t("loader.slow")}</span>}
    </div>
  );
}
