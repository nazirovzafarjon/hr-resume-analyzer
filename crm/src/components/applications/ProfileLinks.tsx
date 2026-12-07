import type { ReactElement } from "react";
import { ExternalLink } from "lucide-react";
import { useLanguage } from "../../contexts/LanguageContext";
import type { ApplicantAnswer } from "../../types/candidate";
import { profileLinksFromAnswers, type ProfileLinkKind } from "../../utils/profileLinks";

// Brand marks (Simple Icons, CC0). lucide-react no longer ships brand icons.
const GITHUB_PATH =
  "M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12";
const LINKEDIN_PATH =
  "M20.447 20.452h-3.554v-5.569c0-1.328-.027-3.037-1.852-3.037-1.853 0-2.136 1.445-2.136 2.939v5.667H9.351V9h3.414v1.561h.046c.477-.9 1.637-1.85 3.37-1.85 3.601 0 4.267 2.37 4.267 5.455v6.286zM5.337 7.433c-1.144 0-2.063-.926-2.063-2.065 0-1.138.92-2.063 2.063-2.063 1.14 0 2.064.925 2.064 2.063 0 1.139-.925 2.065-2.064 2.065zm1.782 13.019H3.555V9h3.564v11.452zM22.225 0H1.771C.792 0 0 .774 0 1.729v20.542C0 23.227.792 24 1.771 24h20.451C23.2 24 24 23.227 24 22.271V1.729C24 .774 23.2 0 22.222 0h.003z";

function BrandIcon({ path }: { path: string }) {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" focusable="false">
      <path d={path} />
    </svg>
  );
}

const ICONS: Record<ProfileLinkKind, ReactElement> = {
  github: <BrandIcon path={GITHUB_PATH} />,
  linkedin: <BrandIcon path={LINKEDIN_PATH} />,
  portfolio: <ExternalLink size={15} aria-hidden="true" />,
};

type ProfileLinksProps = {
  answers: ApplicantAnswer[] | null | undefined;
};

/**
 * The candidate's GitHub, LinkedIn and portfolio links as buttons for HR,
 * marked as candidate-provided and not verified. Renders nothing when the
 * candidate gave none.
 *
 * Only links that pass the same checks as the backend are shown (GitHub and
 * LinkedIn must be the real sites, the portfolio any http(s) link), each
 * opening in a new tab without access to this page (`noopener noreferrer`).
 */
export default function ProfileLinks({ answers }: ProfileLinksProps) {
  const { t } = useLanguage();
  const links = profileLinksFromAnswers(answers ?? []);
  if (links.length === 0) return null;

  const names: Record<ProfileLinkKind, string> = {
    github: "GitHub",
    linkedin: "LinkedIn",
    portfolio: t("applications.profileLinks.portfolio"),
  };

  return (
    <section className="profile-links" aria-label={t("applications.profileLinks.title")}>
      <div className="profile-links-buttons">
        {links.map((link) => (
          <a
            key={link.kind}
            className={`btn btn--secondary btn--sm profile-link profile-link--${link.kind}`}
            href={link.href}
            target="_blank"
            rel="noopener noreferrer nofollow"
            referrerPolicy="no-referrer"
            title={link.href}
            aria-label={t("applications.profileLinks.opensInNewTab", { name: names[link.kind] })}
          >
            <span className="btn-label">
              {ICONS[link.kind]}
              {names[link.kind]}
              {link.kind === "portfolio" && <span className="profile-link-host">{link.host}</span>}
            </span>
          </a>
        ))}
      </div>
      <p className="profile-links-note">{t("applications.profileLinks.unverified")}</p>
    </section>
  );
}
