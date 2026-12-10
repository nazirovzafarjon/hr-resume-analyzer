/** Flag artwork drawn here. Both Uzbek scripts share one flag. */
export type FlagId = "uz" | "ru" | "gb";

type LanguageFlagProps = {
  flag: FlagId;
};

/**
 * A small national flag for the language selector (same artwork as the CRM's
 * crm/src/components/ui/LanguageFlag.tsx), drawn as static inline SVG.
 *
 * Emoji flags are not an option: Windows shows them as two plain letters.
 * The artwork is simplified to what reads at ~20px, and every flag uses the
 * same 3:2 box so the selector does not shift when the language changes.
 * Decorative: the language code or name next to it carries the meaning.
 */
export default function LanguageFlag({ flag }: LanguageFlagProps) {
  return (
    <svg
      className="language-flag"
      viewBox="0 0 30 20"
      aria-hidden="true"
      focusable="false"
      data-flag={flag}
    >
      {flag === "uz" && <UzbekistanFlag />}
      {flag === "ru" && <RussiaFlag />}
      {flag === "gb" && <UnitedKingdomFlag />}
    </svg>
  );
}

/** Blue, white and green bands with red fimbriations; crescent and 12 stars. */
function UzbekistanFlag() {
  const stars: [number, number][] = [
    [10.2, 1.4], [11.5, 1.4], [12.8, 1.4],
    [8.9, 3.1], [10.2, 3.1], [11.5, 3.1], [12.8, 3.1],
    [7.6, 4.8], [8.9, 4.8], [10.2, 4.8], [11.5, 4.8], [12.8, 4.8],
  ];
  return (
    <>
      <rect width="30" height="20" fill="#ffffff" />
      <rect width="30" height="6.2" fill="#0099b5" />
      <rect y="13.8" width="30" height="6.2" fill="#1eb53a" />
      <rect y="6.2" width="30" height="0.8" fill="#ce1126" />
      <rect y="13" width="30" height="0.8" fill="#ce1126" />
      <circle cx="4.6" cy="3.1" r="2.3" fill="#ffffff" />
      <circle cx="5.5" cy="3.1" r="2" fill="#0099b5" />
      {stars.map(([cx, cy]) => (
        <circle key={`${cx}-${cy}`} cx={cx} cy={cy} r="0.42" fill="#ffffff" />
      ))}
    </>
  );
}

/** White, blue and red horizontal bands. */
function RussiaFlag() {
  return (
    <>
      <rect width="30" height="20" fill="#ffffff" />
      <rect y="6.67" width="30" height="6.66" fill="#0039a6" />
      <rect y="13.33" width="30" height="6.67" fill="#d52b1e" />
    </>
  );
}

/**
 * Union Jack in a 3:2 box: white saltire, counterchanged red saltire (each red
 * arm offset clockwise from the diagonal), then the St George cross on top.
 */
function UnitedKingdomFlag() {
  return (
    <>
      <rect width="30" height="20" fill="#012169" />
      <path d="M-3 -2 L33 22 M33 -2 L-3 22" stroke="#ffffff" strokeWidth="4" />
      <path
        fill="#c8102e"
        d="M15 10 L-5.8 -3.9 L-6.54 -2.79 L14.26 11.11 Z
           M15 10 L35.8 -3.9 L35.06 -5.01 L14.26 8.89 Z
           M15 10 L35.8 23.9 L36.54 22.79 L15.74 8.89 Z
           M15 10 L-5.8 23.9 L-5.06 25.01 L15.74 11.11 Z"
      />
      <rect x="11.67" width="6.66" height="20" fill="#ffffff" />
      <rect y="6.67" width="30" height="6.66" fill="#ffffff" />
      <rect x="13" width="4" height="20" fill="#c8102e" />
      <rect y="8" width="30" height="4" fill="#c8102e" />
    </>
  );
}
