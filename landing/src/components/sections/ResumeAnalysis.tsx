import { useState } from "react";
import { Check, Plus } from "lucide-react";
import SectionHeader from "../ui/SectionHeader";
import { useI18n } from "../../i18n";

const SKILLS = ["Python", "FastAPI", "PostgreSQL", "Docker", "REST API", "Git", "Redis", "Linux"];

/** Made-up resumes, in the order of `t.analysis.names`: skills by job, then the skills list. */
const RESUMES = [
  { jobs: [["Python", "FastAPI"], ["PostgreSQL"]], skills: ["REST API", "Git"] },
  { jobs: [["Docker", "Linux"], ["Python"]], skills: ["Redis", "Git"] },
  { jobs: [["REST API", "Python"], ["FastAPI"]], skills: ["Docker", "Linux"] },
  { jobs: [["PostgreSQL"], ["Redis", "Git"]], skills: ["REST API", "Docker"] },
].map((resume) => ({ ...resume, all: [...resume.jobs.flat(), ...resume.skills] }));

/**
 * A resume check the visitor drives: pick the job's requirements and the
 * sample candidates re-rank, with the reason marked on the resume itself.
 * Runs in the browser on fixed sample data and never calls the AI service.
 */
export default function ResumeAnalysis() {
  const { t } = useI18n();
  const c = t.analysis;
  const [required, setRequired] = useState(["Python", "FastAPI", "PostgreSQL", "Docker"]);
  const [selected, setSelected] = useState(0);
  const [warned, setWarned] = useState(false);

  const scores = RESUMES.map(({ all }) =>
    Math.round((required.filter((skill) => all.includes(skill)).length / required.length) * 100),
  );
  const order = scores.map((_, index) => index).sort((a, b) => scores[b] - scores[a] || a - b);
  const best = Math.max(...scores);
  const leaders = c.names.filter((_, index) => scores[index] === best).join(", ");
  const resume = RESUMES[selected];
  const missing = required.filter((skill) => !resume.all.includes(skill));

  function toggle(skill: string) {
    const next = required.includes(skill) ? required.filter((item) => item !== skill) : [...required, skill];
    setWarned(next.length === 0);
    if (next.length > 0) setRequired(next);
  }

  const word = (skill: string) => (
    <span key={skill} className={`cv-word${required.includes(skill) ? " is-hit" : ""}`}>
      {skill}
    </span>
  );

  return (
    <section id="resume-analysis" className="section section--alt" aria-labelledby="analysis-title">
      <div className="container">
        <SectionHeader id="analysis-title" title={c.title} subtitle={c.subtitle} />
        <div className="lab" data-reveal>
          <div className="lab-controls">
            <fieldset className="lab-requirements">
              <legend>{c.requirements}</legend>
              {SKILLS.map((skill) => {
                const on = required.includes(skill);
                return (
                  <button key={skill} type="button" className="lab-chip" aria-pressed={on} onClick={() => toggle(skill)}>
                    {on ? <Check size={15} aria-hidden="true" /> : <Plus size={15} aria-hidden="true" />}
                    {skill}
                  </button>
                );
              })}
            </fieldset>
            <p className="lab-hint" role="status">
              {warned ? c.atLeastOne : c.top.replace("{name}", leaders).replace("{score}", String(best))}
            </p>

            <h3 className="lab-heading" id="lab-ranking">{c.ranking}</h3>
            {/* The list keeps its document order and moves rows with a transform,
                so a re-rank glides instead of jumping. */}
            <ul className="lab-ranking" aria-labelledby="lab-ranking">
              {RESUMES.map((_, index) => (
                <li key={index} style={{ transform: `translateY(${order.indexOf(index) * 100}%)` }}>
                  <button type="button" aria-pressed={selected === index} onClick={() => setSelected(index)}>
                    <span className="lab-name">{c.names[index]}</span>
                    <span className="lab-track" aria-hidden="true">
                      <span style={{ transform: `scaleX(${scores[index] / 100})` }} />
                    </span>
                    <span className="lab-score">{scores[index]}%</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>

          <div className="lab-desk">
            <article key={selected} className="cv">
              <span className="cv-scan" aria-hidden="true" />
              <header>
                <h3>{c.names[selected]}</h3>
                <p>{c.role}</p>
              </header>
              <h4>{c.experience}</h4>
              {resume.jobs.map((skills, index) => (
                <div key={index} className="cv-job">
                  <i style={{ width: `${78 - index * 14}%` }} />
                  <p>
                    <i style={{ width: "18%" }} />
                    {skills.map(word)}
                    <i style={{ width: `${22 + index * 9}%` }} />
                  </p>
                  <i style={{ width: `${56 + index * 21}%` }} />
                </div>
              ))}
              <h4>{c.skills}</h4>
              <p className="cv-skills">{resume.skills.map(word)}</p>
            </article>
            <p className={`lab-missing${missing.length ? "" : " is-clear"}`}>
              {missing.length ? (
                <>
                  <strong>{c.missing}</strong> {missing.join(", ")}
                </>
              ) : (
                c.allFound
              )}
            </p>
          </div>
        </div>
        <p className="lab-note">{c.note}</p>
      </div>
    </section>
  );
}
