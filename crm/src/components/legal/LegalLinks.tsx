import { LANDING_URL } from "../../config";
import { useLanguage } from "../../contexts/LanguageContext";
import type { Language } from "../../contexts/languages";

/** Path prefix of each language on the landing site (landing/src/lib/routes.ts). */
const PREFIX: Record<Language, string> = { uz: "", kiril: "/uz-cyrl", ru: "/ru", en: "/en" };

/** Opens a legal page in a new tab, so a half-filled form is not lost. */
export function LegalLink({ page }: { page: "terms" | "privacy" }) {
  const { t, language } = useLanguage();
  return (
    <a
      className="auth-link"
      href={`${LANDING_URL}${PREFIX[language]}/${page}`}
      target="_blank"
      rel="noopener noreferrer"
    >
      {t(`auth.legal.${page}`)}
    </a>
  );
}

/** On the sign-up pages: creating an account accepts the legal pages. */
export function SignUpLegalNote() {
  const { t } = useLanguage();
  return (
    <p className="auth-legal-note">
      {t("auth.legal.signUpNote")} <LegalLink page="terms" /> · <LegalLink page="privacy" />
    </p>
  );
}
