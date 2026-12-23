import type { ReactNode } from "react";
import "@fontsource-variable/geologica/wght.css";
import "../../styles/auth.css";
import ThemeToggle from "../ui/ThemeToggle";
import LanguageSelector from "../ui/LanguageSelector";
import BrandMark from "../brand/BrandMark";
import BrandName from "../brand/BrandName";
import AuthShowcase from "./AuthShowcase";
import type { AuthAudience } from "./AuthRoleSwitch";
import { Link } from "react-router-dom";
import { LANDING_URL } from "../../config";
import { useLanguage } from "../../contexts/LanguageContext";
import { LegalLink } from "../legal/LegalLinks";
import { isMiniApp } from "../../telegram/miniApp";

type AuthLayoutProps = {
  children: ReactNode;
  /** Shows the illustrated panel for this side of the product on wide screens. */
  audience?: AuthAudience;
};

/**
 * Shared shell for every authentication page: brand header (with theme and
 * language so a visitor can set preferences before signing in), the centered
 * card area and a small footer.
 */
export default function AuthLayout({ children, audience }: AuthLayoutProps) {
  const { t } = useLanguage();
  const brand = (
    <>
      <BrandMark className="auth-brand-mark" />
      <span className="auth-brand-text">
        <BrandName className="auth-brand-name" />
        <span className="auth-brand-tag">{t(audience === "candidate" ? "portal.tagline" : "app.tagline")}</span>
      </span>
    </>
  );

  return (
    <div className={`auth-page${audience ? " auth-page--split" : ""}`}>
      <div className="auth-topbar">
        {isMiniApp() ? (
          // Inside Telegram the landing page would only leave the app.
          <span className="auth-brand">{brand}</span>
        ) : (
          <Link to={LANDING_URL} className="auth-brand" aria-label={t("auth.home")}>
            {brand}
          </Link>
        )}

        <div className="auth-toolbar">
          <ThemeToggle />
          <LanguageSelector />
        </div>
      </div>

      <main className="auth-main">{children}</main>

      <footer className="auth-footer">
        <p>
          © {new Date().getFullYear()} {t("app.name")} · {t("auth.footerNote")}
        </p>
        <p>
          <LegalLink page="terms" /> · <LegalLink page="privacy" />
        </p>
      </footer>

      {audience && <AuthShowcase key={audience} audience={audience} />}
    </div>
  );
}
