import { useEffect, useRef } from "react";
import { ArrowRight } from "lucide-react";
import { useI18n } from "../../i18n";
import { appLinks } from "../../lib/config";
import { startPaperField } from "../../lib/paperField";

/**
 * A pinned stage: scrolling through the section drives the sheet scene
 * (lib/paperField.ts) and, through the `--p` custom property (0 → 2), the copy
 * that belongs to each of its three moments. All copy stays in the document;
 * with reduced motion nothing is pinned and it simply reads top to bottom.
 */
export default function Hero() {
  const { t } = useI18n();
  const sectionRef = useRef<HTMLElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const introRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const section = sectionRef.current!;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let progress = 0;
    const onScroll = () => {
      const { top, height } = section.getBoundingClientRect();
      progress = 2 * Math.min(1, Math.max(0, -top / Math.max(1, height - window.innerHeight)));
      section.style.setProperty("--p", progress.toFixed(3));
    };
    if (!still) {
      onScroll();
      window.addEventListener("scroll", onScroll, { passive: true });
      window.addEventListener("resize", onScroll);
    }
    const stop = startPaperField(canvasRef.current!, introRef.current!, () => progress, still);
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
      stop?.();
    };
  }, []);

  return (
    <section ref={sectionRef} className="hero" aria-labelledby="hero-title">
      <div className="hero-stage">
        <canvas ref={canvasRef} className="hero-canvas" aria-hidden="true" />
        <div className="container hero-copy">
          {/* Tabbing back into the links after they faded out returns to them. */}
          <div
            ref={introRef}
            className="hero-moment hero-moment--intro"
            onFocus={() => {
              if (Number(sectionRef.current!.style.getPropertyValue("--p")) > 0.2) window.scrollTo({ top: 0 });
            }}
          >
            <h1 id="hero-title" className="hero-title">
              <span className="hero-title-lead">{t.hero.titleLead}</span> <span className="marker">{t.hero.titleTail}</span>
            </h1>
            <p className="hero-subtitle">{t.hero.subtitle}</p>
            <div className="hero-actions">
              {/* Two audiences, two doors: companies go to the HR workspace,
                  job seekers to the candidate side of the platform. */}
              <a className="btn btn--lg" href={appLinks.register}>
                {t.hero.primaryCta}
                <ArrowRight size={18} aria-hidden="true" />
              </a>
              <a className="btn btn--secondary btn--lg" href="#for-candidates">
                {t.hero.secondaryCta}
              </a>
            </div>
            <a className="hero-track" href={appLinks.candidateLogin}>
              {t.hero.trackApplication}
              <ArrowRight size={14} aria-hidden="true" />
            </a>
          </div>
          {t.hero.steps.map((step, index) => (
            <div key={step.title} className={`hero-moment hero-moment--${index + 1}`}>
              <h2 className="hero-step-title">{step.title}</h2>
              <p className="hero-subtitle">{step.text}</p>
              {index === 1 && <p className="hero-sample">{t.common.sampleData}</p>}
            </div>
          ))}
        </div>
        <span className="hero-progress" aria-hidden="true" />
      </div>
    </section>
  );
}
