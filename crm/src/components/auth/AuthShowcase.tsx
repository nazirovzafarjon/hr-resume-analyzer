import type { CSSProperties, PointerEvent } from "react";
import { Check } from "lucide-react";
import BrandMark from "../brand/BrandMark";
import { useLanguage } from "../../contexts/LanguageContext";
import type { AuthAudience } from "./AuthRoleSwitch";

/** Sample scores, back sheet first. */
const SCORES = [81, 87, 92];

/** Leans the sheets a little towards the pointer (CSS reads --x / --y, -1 … 1). */
function lean(event: PointerEvent<HTMLElement>) {
  const box = event.currentTarget.getBoundingClientRect();
  event.currentTarget.style.setProperty("--x", (((event.clientX - box.left) / box.width) * 2 - 1).toFixed(2));
  event.currentTarget.style.setProperty("--y", (((event.clientY - box.top) / box.height) * 2 - 1).toFixed(2));
}

/**
 * The panel beside the sign-in and sign-up forms on wide screens: the landing
 * page's resume sheets, showing HR a ranked shortlist and candidates the
 * progress of an application. An illustration only; CSS hides it below 1024px.
 */
export default function AuthShowcase({ audience }: { audience: AuthAudience }) {
  const { t } = useLanguage();
  return (
    <aside className="auth-showcase" onPointerMove={lean}>
      <div className="auth-showcase__sheets" aria-hidden="true">
        {audience === "hr" ? (
          SCORES.map((score, index) => (
            <div key={score} className="auth-sheet" style={{ "--i": index - 1 } as CSSProperties}>
              <p className="auth-sheet__score">
                {score}
                <span>%</span>
              </p>
              <span className="auth-sheet__bar">
                <span style={{ width: `${score}%` }} />
              </span>
              <i />
              <i />
              <i />
              <BrandMark className="auth-sheet__mark" />
            </div>
          ))
        ) : (
          <div className="auth-sheet auth-sheet--steps" style={{ "--i": 0.4 } as CSSProperties}>
            <ol>
              {["sent", "analyzed", "review", "interview"].map((step, index) => (
                <li key={step} className={index < 3 ? "is-done" : undefined}>
                  <span>{index < 3 && <Check size={14} strokeWidth={3} />}</span>
                  {t(`auth.showcase.candidate.${step}`)}
                </li>
              ))}
            </ol>
            <BrandMark className="auth-sheet__mark" />
          </div>
        )}
      </div>
      <div className="auth-showcase__copy">
        <p className="auth-showcase__title">{t(`auth.showcase.${audience}.title`)}</p>
        <p>{t(`auth.showcase.${audience}.text`)}</p>
      </div>
    </aside>
  );
}
