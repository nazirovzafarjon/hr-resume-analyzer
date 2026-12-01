import { ArrowRight, Check, MessageSquare, ShieldCheck, Sparkles, Workflow } from "lucide-react";
import SectionHeader from "../ui/SectionHeader";
import { useI18n } from "../../i18n";
import { appLinks } from "../../lib/config";
import { useSignedIn } from "../../hooks/useSignedIn";

// Same order as t.trust.pillars: AI screening, workflow, security.
const ICONS = [Sparkles, Workflow, ShieldCheck];

/**
 * Trust without borrowed credibility. YolLab is an early-access MVP, so this
 * section has no logos, testimonials, user counts or efficiency figures: it
 * lists capabilities a visitor can verify in the product today, then invites
 * HR teams into early access. Keep every point true to the current product
 * (see the copy rule in i18n/en.ts).
 */
export default function Trust() {
  const { t } = useI18n();
  const signedIn = useSignedIn();
  const ea = t.trust.earlyAccess;

  return (
    <section id="trust" className="section" aria-labelledby="trust-title">
      <div className="container">
        <SectionHeader id="trust-title" eyebrow={t.trust.eyebrow} title={t.trust.title} subtitle={t.trust.subtitle} />

        <ul className="trust-grid">
          {t.trust.pillars.map((pillar, index) => {
            const Icon = ICONS[index];
            return (
              <li key={pillar.title} className="card trust-pillar" data-reveal>
                <span className="icon-tile" aria-hidden="true">
                  <Icon size={20} />
                </span>
                <h3>{pillar.title}</h3>
                <p>{pillar.text}</p>
                <ul className="trust-points">
                  {pillar.points.map((point) => (
                    <li key={point}>
                      <Check size={16} strokeWidth={2.5} aria-hidden="true" />
                      <span>{point}</span>
                    </li>
                  ))}
                </ul>
              </li>
            );
          })}
        </ul>

        <div className="early-access" data-reveal>
          <div className="early-access-copy">
            <p className="early-access-badge">
              <span className="early-access-dot" aria-hidden="true" />
              {ea.badge}
            </p>
            <h3 className="early-access-title">{ea.title}</h3>
            <p className="early-access-text">{ea.text}</p>
            <ol className="early-access-steps">
              {ea.steps.map((step, index) => (
                <li key={step.title}>
                  <span className="early-access-step-number" aria-hidden="true">
                    {index + 1}
                  </span>
                  <span>
                    <strong>{step.title}</strong>
                    <span>{step.text}</span>
                  </span>
                </li>
              ))}
            </ol>
          </div>
          <div className="early-access-actions">
            <a className="btn btn--lg" href={signedIn ? appLinks.workspace : appLinks.register}>
              {signedIn ? t.nav.openWorkspace : ea.primary}
              <ArrowRight size={18} aria-hidden="true" />
            </a>
            <a className="btn btn--secondary btn--lg" href="#contact">
              <MessageSquare size={18} aria-hidden="true" />
              {ea.secondary}
            </a>
          </div>
        </div>
      </div>
    </section>
  );
}
