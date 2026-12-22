import { ArrowRight, Info } from "lucide-react";
import ApplicationMirror from "../visuals/ApplicationMirror";
import SectionHeader from "../ui/SectionHeader";
import { useI18n } from "../../i18n";
import { appLinks } from "../../lib/config";

/** The candidate side of the platform: apply, track, understand, prepare. */
export default function ForCandidates() {
  const { t } = useI18n();
  return (
    <section id="for-candidates" className="section" aria-labelledby="candidates-title">
      <div className="container">
        <SectionHeader id="candidates-title" title={t.candidates.title} subtitle={t.candidates.subtitle} />
        <ApplicationMirror />
        <p className="visual-caption">{t.common.sampleData}</p>
        <ul className="candidate-points">
          {t.candidates.points.map((point) => (
            <li key={point.title} data-reveal>
              <h3>{point.title}</h3>
              <p>{point.text}</p>
            </li>
          ))}
        </ul>
        <div className="hero-actions">
          <a className="btn btn--lg" href={appLinks.candidateRegister}>
            {t.candidates.primary}
            <ArrowRight size={18} aria-hidden="true" />
          </a>
          <a className="btn btn--secondary btn--lg" href={appLinks.candidateLogin}>
            {t.candidates.secondary}
          </a>
        </div>
        {/* Deliberately modest: the portal shows progress and resume fit, not a
            promise of detailed rejection reasons. */}
        <p className="section-note">
          <Info size={16} aria-hidden="true" />
          {t.candidates.note}
        </p>
      </div>
    </section>
  );
}
