type SectionHeaderProps = {
  id: string;
  title: string;
  subtitle?: string;
  align?: "center" | "start";
};

/** h2 + lead paragraph used at the top of every landing section. */
export default function SectionHeader({ id, title, subtitle, align = "start" }: SectionHeaderProps) {
  return (
    <header className={`section-header section-header--${align}`} data-reveal>
      <h2 id={id} className="section-title">{title}</h2>
      {subtitle && <p className="section-subtitle">{subtitle}</p>}
    </header>
  );
}
