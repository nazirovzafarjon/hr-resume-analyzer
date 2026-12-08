import { ArrowLeft, ArrowRight, Mail } from "lucide-react";
import { useDocumentMeta } from "../hooks/useDocumentMeta";
import { useI18n } from "../i18n";
import { CONTACT_EMAIL } from "../lib/config";

type LegalPageProps = {
  page: "privacy" | "terms";
};

/**
 * Privacy Policy or Terms of Service. The copy lives in the dictionaries
 * (`t.legal`), so every language gets its own prerendered page. Questions and
 * deletion requests go through the landing's contact form, plus the contact
 * email when the build sets one (VITE_CONTACT_EMAIL).
 */
export default function LegalPage({ page }: LegalPageProps) {
  const { t, homeHref, href } = useI18n();
  const doc = t.legal[page];
  const other = page === "privacy" ? "terms" : "privacy";
  useDocumentMeta(`${doc.title} — ${t.common.appName}`, doc.lead);

  return (
    <article className="legal-page" aria-labelledby="page-title">
      <div className="container legal-page-inner">
        <header className="legal-head">
          <p className="legal-badge">{t.legal.demoBadge}</p>
          <h1 id="page-title">{doc.title}</h1>
          <p className="legal-updated">
            {t.legal.updatedLabel}: {t.legal.updatedDate}
          </p>
          <p className="legal-lead">{doc.lead}</p>
        </header>

        {doc.sections.map((section, index) => (
          <section key={section.title} className="legal-section" aria-labelledby={`legal-section-${index}`}>
            <h2 id={`legal-section-${index}`}>{section.title}</h2>
            {section.text && <p>{section.text}</p>}
            {section.items && (
              <ul>
                {section.items.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            )}
          </section>
        ))}

        <section className="legal-section legal-contact" aria-labelledby="legal-contact-title">
          <h2 id="legal-contact-title">{t.legal.contactTitle}</h2>
          <p>{t.legal.contactText}</p>
          <div className="legal-contact-links">
            <a href={`${homeHref}#contact`}>
              {t.legal.contactFormLink}
              <ArrowRight size={16} aria-hidden="true" />
            </a>
            {CONTACT_EMAIL && (
              <a href={`mailto:${CONTACT_EMAIL}`}>
                <Mail size={16} aria-hidden="true" />
                {CONTACT_EMAIL}
              </a>
            )}
          </div>
        </section>

        <footer className="legal-foot">
          <p>
            {t.legal.seeAlso}: <a href={href(other)}>{t.legal[other].title}</a>
          </p>
          <a className="btn btn--secondary" href={homeHref}>
            <ArrowLeft size={16} aria-hidden="true" />
            {t.legal.back}
          </a>
        </footer>
      </div>
    </article>
  );
}
