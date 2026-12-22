import type { ReactNode } from "react";
import { useLanguage } from "../../contexts/LanguageContext";

type AuthCardProps = {
  title: string;
  subtitle?: string;
  children: ReactNode;
  /** Optional secondary navigation below the form (e.g. "Go to login"). */
  footer?: ReactNode;
  /** Wider card for pages with extra content (reset-password choices). */
  wide?: boolean;
  /** Optional control above the heading (the HR / Candidate switch). */
  header?: ReactNode;
};

/** Surface card with the page heading, supporting text and form content. */
export default function AuthCard({ title, subtitle, children, footer, wide, header }: AuthCardProps) {
  const { t } = useLanguage();
  return (
    <section className={`auth-card${wide ? " auth-card--wide" : ""}`}>
      {header}
      <h1 className="auth-title">{title}</h1>
      {subtitle && <p className="auth-subtitle">{subtitle}</p>}
      {children}
      {footer && (
        <nav className="auth-nav" aria-label={t("auth.pages")}>
          {footer}
        </nav>
      )}
    </section>
  );
}
