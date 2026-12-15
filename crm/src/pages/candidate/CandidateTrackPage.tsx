import { Fragment, useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import AuthLayout from "../../components/auth/AuthLayout";
import AuthCard from "../../components/auth/AuthCard";
import AuthButton from "../../components/auth/AuthButton";
import AuthMessage from "../../components/auth/AuthMessage";
import PageMeta from "../../components/seo/PageMeta";
import CandidateStatusBadge from "../../components/candidate/CandidateStatusBadge";
import { useCandidateAuth } from "../../context/CandidateAuthContext";
import { useLanguage, type Language } from "../../contexts/LanguageContext";
import { hasChosenLanguage } from "../../contexts/languageStorage";
import {
  claimTrackedApplication,
  trackApplication,
  type TrackedApplication,
} from "../../services/candidateEmailService";
import { ApiError, getErrorMessage } from "../../utils/apiError";
import { formatDate, formatDateTime } from "../../utils/date";

const LANGUAGES: Language[] = ["uz", "kiril", "ru", "en"];

function asLanguage(value: string | null | undefined): Language | null {
  return LANGUAGES.includes(value as Language) ? (value as Language) : null;
}

type State =
  | { kind: "loading" }
  | { kind: "invalid"; message: string }
  | { kind: "ready"; data: TrackedApplication };

/**
 * /candidate/track?token=… — opened from the emails a candidate gets about
 * their application. Shows that one application's status and the interviews
 * ahead without signing in; a signed-in candidate whose verified email matches can add it to their
 * account.
 */
export default function CandidateTrackPage() {
  const { t, setLanguage } = useLanguage();
  const [searchParams] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  const { isAuthenticated } = useCandidateAuth();
  const token = searchParams.get("token") ?? "";
  const requestedLanguage = asLanguage(searchParams.get("lang"));

  const [state, setState] = useState<State>({ kind: "loading" });
  const [claiming, setClaiming] = useState(false);
  const [claimError, setClaimError] = useState<string | null>(null);

  useEffect(() => {
    // The email's language links ask for a language explicitly.
    if (requestedLanguage) setLanguage(requestedLanguage, { persist: false });
  }, [requestedLanguage, setLanguage]);

  useEffect(() => {
    let cancelled = false;
    trackApplication(token)
      .then((data) => {
        if (cancelled) return;
        if (!requestedLanguage && !hasChosenLanguage()) {
          const emailLanguage = asLanguage(data.language);
          if (emailLanguage) setLanguage(emailLanguage, { persist: false });
        }
        setState({ kind: "ready", data });
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        const gone = err instanceof ApiError && (err.status === 410 || err.status === 422);
        setState({ kind: "invalid", message: gone ? t("portal.track.invalid") : getErrorMessage(err) });
      });
    return () => {
      cancelled = true;
    };
    // The page loads once per token; language changes must not refetch.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  async function claim() {
    setClaiming(true);
    setClaimError(null);
    try {
      const { application_id } = await claimTrackedApplication(token);
      navigate(`/candidate/applications/${application_id}`);
    } catch (err) {
      setClaimError(getErrorMessage(err));
    } finally {
      setClaiming(false);
    }
  }

  const next = encodeURIComponent(`${location.pathname}${location.search}`);

  return (
    <AuthLayout>
      <PageMeta title={t("portal.track.title")} noindex />
      <AuthCard title={t("portal.track.title")} subtitle={t("portal.track.subtitle")}>
        {state.kind === "loading" && <p className="auth-subtitle">{t("portal.loading")}</p>}
        {state.kind === "invalid" && <AuthMessage type="error">{state.message}</AuthMessage>}
        {state.kind === "ready" && (
          <>
            <dl className="track-summary">
              <dt>{t("portal.track.position")}</dt>
              <dd>{state.data.position}</dd>
              <dt>{t("portal.track.company")}</dt>
              <dd>{state.data.company_name ?? t("portal.track.companyHidden")}</dd>
              <dt>{t("portal.track.status")}</dt>
              <dd>
                <CandidateStatusBadge status={state.data.status} />
              </dd>
              <dt>{t("portal.track.submitted")}</dt>
              <dd>{formatDate(state.data.submitted_at)}</dd>
              {(state.data.interviews ?? []).map((interview) => (
                <Fragment key={`${interview.scheduled_at}-${interview.meeting_link ?? ""}`}>
                  <dt>{t("portal.track.interview")}</dt>
                  <dd>
                    {formatDateTime(interview.scheduled_at)} ·{" "}
                    {t("portal.interviews.minutes", { count: interview.duration_minutes })}
                    {interview.meeting_link && (
                      <>
                        <br />
                        <a className="auth-link" href={interview.meeting_link} target="_blank" rel="noopener noreferrer">
                          {t("portal.interviews.join")}
                        </a>
                      </>
                    )}
                  </dd>
                </Fragment>
              ))}
            </dl>

            {state.data.emails_stopped && <AuthMessage type="success">{t("portal.track.emailsStopped")}</AuthMessage>}

            {state.data.linked ? (
              <p className="auth-subtitle">
                {t("portal.track.linked")}{" "}
                {isAuthenticated && (
                  <Link className="auth-link" to="/candidate/applications">
                    {t("portal.track.openPortal")}
                  </Link>
                )}
              </p>
            ) : isAuthenticated ? (
              <div className="track-actions">
                {claimError && <AuthMessage type="error">{claimError}</AuthMessage>}
                <AuthButton type="button" onClick={claim} loading={claiming} fullWidth>
                  {t("portal.track.claim")}
                </AuthButton>
                <p className="field-hint">{t("portal.track.claimHint")}</p>
              </div>
            ) : (
              <div className="track-actions">
                <p className="auth-subtitle">{t("portal.track.signUpNote")}</p>
                <Link className="btn btn--primary btn--block" to={`/candidate/register?next=${next}`}>
                  {t("portal.track.register")}
                </Link>
                <Link className="btn btn--secondary btn--block" to={`/candidate/login?next=${next}`}>
                  {t("portal.track.signIn")}
                </Link>
              </div>
            )}
          </>
        )}
      </AuthCard>
    </AuthLayout>
  );
}
