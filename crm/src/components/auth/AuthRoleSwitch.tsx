import { Link } from "react-router-dom";
import { Briefcase, UserRound } from "lucide-react";
import { useLanguage } from "../../contexts/LanguageContext";
import { safeNext } from "../candidate/safeNext";

export type AuthAudience = "hr" | "candidate";
export type AuthRoleSwitchMode = "login" | "register";

type AuthRoleSwitchProps = {
  /** Which side of the product this page signs into. */
  active: AuthAudience;
  /** Sign-in pages switch to sign-in, sign-up pages to sign-up. */
  mode: AuthRoleSwitchMode;
  /** Candidate return path (`?next=`), carried over only when it is safe. */
  next?: string | null;
};

const PATHS: Record<AuthAudience, Record<AuthRoleSwitchMode, string>> = {
  hr: { login: "/login", register: "/register" },
  candidate: { login: "/candidate/login", register: "/candidate/register" },
};

/**
 * "Continue as HR" / "Continue as a Candidate" switch above the auth card
 * heading. It only navigates between the HR and Candidate Portal pages; each
 * side keeps its own endpoints and sessions, so nothing here grants a role.
 */
export default function AuthRoleSwitch({ active, mode, next }: AuthRoleSwitchProps) {
  const { t } = useLanguage();
  // Only the candidate pages read `next`, and only an in-app path is kept.
  const candidateNext = next && safeNext(next) === next ? next : null;

  const options: {
    audience: AuthAudience;
    label: string;
    title: string;
    Icon: typeof Briefcase;
  }[] = [
    {
      audience: "hr",
      label: t("auth.roleSwitch.hr"),
      title: t("auth.roleSwitch.hrShort"),
      Icon: Briefcase,
    },
    {
      audience: "candidate",
      label: t("auth.roleSwitch.candidate"),
      title: t("auth.roleSwitch.candidateShort"),
      Icon: UserRound,
    },
  ];

  return (
    <nav className="auth-role-switch" aria-label={t("auth.roleSwitch.label")}>
      {options.map(({ audience, label, title, Icon }) => {
        const isActive = audience === active;
        let to = PATHS[audience][mode];
        if (audience === "candidate" && candidateNext) {
          to += `?next=${encodeURIComponent(candidateNext)}`;
        }
        return (
          <Link
            key={audience}
            to={to}
            replace
            className={`auth-role-switch__option${isActive ? " is-active" : ""}`}
            aria-current={isActive ? "page" : undefined}
            aria-label={label}
          >
            <span className="auth-role-switch__icon" aria-hidden="true">
              <Icon size={18} strokeWidth={2} />
            </span>
            <span className="auth-role-switch__text" aria-hidden="true">
              <span className="auth-role-switch__caption">{t("auth.roleSwitch.caption")}</span>
              <span className="auth-role-switch__title">{title}</span>
            </span>
          </Link>
        );
      })}
    </nav>
  );
}
