import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import AuthButton from "../../components/auth/AuthButton";
import AuthCard from "../../components/auth/AuthCard";
import AuthLayout from "../../components/auth/AuthLayout";
import BrandMark from "../../components/brand/BrandMark";
import PageMeta from "../../components/seo/PageMeta";
import Spinner from "../../components/ui/Spinner";
import { useAuth } from "../../context/AuthContext";
import { useCandidateAuth } from "../../context/CandidateAuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { openTelegramSession, type TelegramKind } from "../../services/telegramService";
import { launchDestination as destination } from "../../telegram/launchDestination";
import { getMiniApp, isTelegramWebview } from "../../telegram/miniApp";
import { ApiError, getErrorMessage } from "../../utils/apiError";
import "../../styles/telegram.css";

type Failure = "notLinked" | "expired" | "error";

function kindParam(value: string | null): TelegramKind | null {
  return value === "hr" || value === "candidate" ? value : null;
}

/**
 * `/tg` — where the bot opens the Mini App (`?as=hr|candidate&next=/page`).
 *
 * Trades Telegram's signed launch data for a session of the linked account
 * and moves on to the requested page, replacing this entry so the back
 * button never returns here. Opened in a regular browser it just goes home.
 */
export default function TelegramLaunchPage() {
  const { t } = useLanguage();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const { signIn: signInHr, isAuthenticated: hasHrSession } = useAuth();
  const { signIn: signInCandidate, isAuthenticated: hasCandidateSession } = useCandidateAuth();
  const requested = kindParam(params.get("as"));
  const next = params.get("next");
  // Inside Telegram without launch data (something in between reloaded the
  // page without Telegram's URL fragment) the user must reopen the app.
  const [failure, setFailure] = useState<Failure | null>(() =>
    !getMiniApp() && isTelegramWebview() ? "expired" : null,
  );
  const [errorText, setErrorText] = useState("");
  const [attempt, setAttempt] = useState(0);
  // One exchange per attempt (StrictMode runs effects twice in development).
  const started = useRef<number | null>(null);

  useEffect(() => {
    if (started.current === attempt) return;
    started.current = attempt;
    const miniApp = getMiniApp();
    if (!miniApp) {
      // A regular browser: this page has nothing to do.
      if (!isTelegramWebview()) navigate("/", { replace: true });
      return;
    }
    openTelegramSession(miniApp.initData, requested)
      .then((session) => {
        if (session.kind === "hr") signInHr(session);
        else signInCandidate(session);
        navigate(destination(session.kind, next), { replace: true });
      })
      .catch((error: unknown) => {
        const status = error instanceof ApiError ? error.status : 0;
        if (status === 401) {
          // Telegram reuses the launch data when the app is reloaded; once
          // it is too old, a session stored by this launch still works.
          const kind = requested ?? (hasHrSession ? "hr" : hasCandidateSession ? "candidate" : null);
          const stored = kind === "hr" ? hasHrSession : kind === "candidate" ? hasCandidateSession : false;
          if (kind && stored) {
            navigate(destination(kind, next), { replace: true });
            return;
          }
        }
        setErrorText(getErrorMessage(error));
        setFailure(status === 404 ? "notLinked" : status === 401 ? "expired" : "error");
      });
  }, [attempt, requested, next, navigate, signInHr, signInCandidate, hasHrSession, hasCandidateSession]);

  if (failure === null) {
    return (
      <div className="telegram-launch" role="status" aria-live="polite">
        <PageMeta title={t("telegramApp.signingIn")} noindex />
        <BrandMark className="telegram-launch-mark" />
        <Spinner />
        <p className="telegram-launch-text">{t("telegramApp.signingIn")}</p>
      </div>
    );
  }

  if (failure === "notLinked") {
    return (
      <AuthLayout>
        <PageMeta title={t("telegramApp.notLinkedTitle")} noindex />
        <AuthCard title={t("telegramApp.notLinkedTitle")} subtitle={t("telegramApp.notLinkedText")}>
          <div className="telegram-launch-actions">
            {requested !== "candidate" && (
              <AuthButton type="button" fullWidth onClick={() => navigate("/login", { replace: true })}>
                {t("telegramApp.signInHr")}
              </AuthButton>
            )}
            {requested !== "hr" && (
              <AuthButton
                type="button"
                fullWidth
                variant={requested === "candidate" ? "primary" : "secondary"}
                onClick={() => navigate("/candidate/login", { replace: true })}
              >
                {t("telegramApp.signInCandidate")}
              </AuthButton>
            )}
          </div>
        </AuthCard>
      </AuthLayout>
    );
  }

  const expired = failure === "expired";
  return (
    <AuthLayout>
      <PageMeta title={t(expired ? "telegramApp.expiredTitle" : "telegramApp.errorTitle")} noindex />
      <AuthCard
        title={t(expired ? "telegramApp.expiredTitle" : "telegramApp.errorTitle")}
        subtitle={expired ? t("telegramApp.expiredText") : errorText || undefined}
      >
        <div className="telegram-launch-actions">
          {expired ? (
            getMiniApp() && (
              <AuthButton type="button" fullWidth onClick={() => getMiniApp()?.close()}>
                {t("telegramApp.close")}
              </AuthButton>
            )
          ) : (
            <AuthButton
              type="button"
              fullWidth
              onClick={() => {
                setFailure(null);
                setAttempt((value) => value + 1);
              }}
            >
              {t("telegramApp.retry")}
            </AuthButton>
          )}
        </div>
      </AuthCard>
    </AuthLayout>
  );
}
