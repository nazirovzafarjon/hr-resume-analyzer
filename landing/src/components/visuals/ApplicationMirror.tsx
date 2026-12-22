import { useState } from "react";
import { ArrowRight, Bell, Check, Lock, RotateCcw } from "lucide-react";
import { useI18n } from "../../i18n";

/** The first two timeline steps are already done; HR review is where the demo starts. */
const FIRST = 2;

/**
 * One application seen from both sides. The visitor plays HR; each action
 * shows up on the candidate's side, and the internal note never does.
 */
export default function ApplicationMirror() {
  const { t } = useI18n();
  const { mirror: m, sample } = t.candidates;
  const [stage, setStage] = useState(FIRST);
  const at = stage - FIRST;
  const last = stage === sample.steps.length - 1;

  return (
    <div className="mirror" role="group" aria-label={m.label} data-reveal>
      <div className="mirror-side">
        <p className="mirror-label">{m.hr}</p>
        <div className="mirror-person">
          <span className="avatar avatar--lg" aria-hidden="true">{t.analysis.names[0].charAt(0)}</span>
          <div>
            <p className="mirror-name">{t.analysis.names[0]}</p>
            <p className="mirror-role">{sample.role}</p>
          </div>
          <span className="pill pill--primary">{m.statuses[at]}</span>
        </div>
        <p className="mirror-score">
          <strong>{sample.match}</strong> {sample.matchLabel}
        </p>
        <p className="mirror-note">
          <strong>
            <Lock size={14} aria-hidden="true" />
            {m.privateLabel}
          </strong>
          {m.privateNote}
        </p>
        <button type="button" className={`btn btn--lg${last ? " btn--secondary" : ""}`} onClick={() => setStage(last ? FIRST : stage + 1)}>
          {m.actions[at]}
          {last ? <RotateCcw size={17} aria-hidden="true" /> : <ArrowRight size={18} aria-hidden="true" />}
        </button>
      </div>

      <div className="mirror-link" aria-hidden="true">
        {at > 0 && <span key={stage} className="mirror-sheet" />}
      </div>

      <div className="mirror-side mirror-side--candidate">
        <p className="mirror-label">{m.candidate}</p>
        <p key={stage} className="mirror-notice" role="status">
          <Bell size={16} aria-hidden="true" />
          {m.notices[at]}
        </p>
        <ol className="timeline-card-steps">
          {sample.steps.map((step, index) => {
            const state = index < stage || last ? "done" : index === stage ? "current" : "upcoming";
            return (
              <li key={step} className={`timeline-card-step timeline-card-step--${state}`}>
                <span className="timeline-card-marker" aria-hidden="true">
                  {state === "done" && <Check size={12} />}
                </span>
                <span>
                  <strong>{step}</strong>
                  <span>{state === "done" ? m.done : state === "current" ? sample.current : sample.upcoming}</span>
                </span>
              </li>
            );
          })}
        </ol>
        <div className="timeline-card-match">
          <span>{sample.matchLabel}</span>
          <strong>{sample.match}</strong>
        </div>
      </div>
    </div>
  );
}
