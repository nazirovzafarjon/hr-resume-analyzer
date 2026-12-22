import SectionHeader from "../ui/SectionHeader";
import { useI18n } from "../../i18n";

export default function Features() {
  const { t } = useI18n();
  return (
    <section id="features" className="section" aria-labelledby="features-title">
      <div className="container">
        <SectionHeader id="features-title" title={t.features.title} subtitle={t.features.subtitle} />
        <ul className="feature-rows">
          {t.features.items.map((item) => (
            <li key={item.title} data-reveal>
              <h3>
                <span className="marker marker--hover">{item.title}</span>
              </h3>
              <p>{item.text}</p>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
