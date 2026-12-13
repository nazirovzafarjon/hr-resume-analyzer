import { CheckCircle2, UsersRound } from "lucide-react";
import PageHeader from "../../components/ui/PageHeader";
import PageMeta from "../../components/seo/PageMeta";
import Card from "../../components/ui/Card";
import Button from "../../components/ui/Button";
import EmptyState from "../../components/ui/EmptyState";
import { useLanguage } from "../../contexts/LanguageContext";

const PLANNED = ["team.planned.invite", "team.planned.roles", "team.planned.shared"] as const;

/**
 * /team — the company workspace (colleagues, roles, shared vacancies). Not
 * built yet: the menu item is there so HR can see it is on the way, and this
 * page says so. Nothing here talks to the API.
 */
export default function TeamPage() {
  const { t } = useLanguage();

  return (
    <div className="page">
      <PageMeta title={t("nav.team")} noindex />
      <PageHeader title={t("nav.team")} description={t("team.description")} />
      <Card>
        <EmptyState
          icon={<UsersRound size={24} aria-hidden="true" />}
          title={t("team.comingSoon")}
          message={t("team.message")}
          action={
            <Button to="/dashboard" variant="secondary">
              {t("team.backToDashboard")}
            </Button>
          }
        />
        <ul className="team-planned" aria-label={t("team.plannedLabel")}>
          {PLANNED.map((key) => (
            <li key={key}>
              <CheckCircle2 size={16} aria-hidden="true" />
              <span>{t(key)}</span>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
