import { useI18n } from "../../i18n";
import BrandMark from "./BrandMark";

/** Brand lockup: the folded-page mark the CRM uses in its sidebar and auth pages. Links to the home page in the current language. */
export default function Logo() {
  const { t, homeHref } = useI18n();
  return (
    <a className="logo" href={homeHref} aria-label={t.nav.home}>
      <BrandMark className="logo-mark" />
      <span className="logo-name">
        Yol<span className="logo-name-accent">Lab</span>
      </span>
    </a>
  );
}
