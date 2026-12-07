import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import AuthLayout from "../../components/auth/AuthLayout";
import AuthCard from "../../components/auth/AuthCard";
import AuthButton from "../../components/auth/AuthButton";
import AuthMessage from "../../components/auth/AuthMessage";
import PageMeta from "../../components/seo/PageMeta";
import { useLanguage, type Language } from "../../contexts/LanguageContext";
import { hasChosenLanguage } from "../../contexts/languageStorage";
import { optOutOfCandidateEmails, type OptOutReason } from "../../services/candidateEmailService";
import { ApiError, getErrorMessage } from "../../utils/apiError";

const LANGUAGES: Language[] = ["uz", "kiril", "ru", "en"];

/**
 * /candidate/email-settings?token=… — the "not me / stop emails" link of the
 * email a candidate gets when HR uploads their CV. Nothing happens on open:
 * link scanners only load pages, so the choice is an explicit button press.
 */
export default function CandidateEmailSettingsPage() {
  const { t, setLanguage } = useLanguage();
  const [searchParams] = useSearchParams();
  const token = searchParams.get("token") ?? "";
  const lang = searchParams.get("lang");

  const [busy, setBusy] = useState<OptOutReason | null>(null);
  const [done, setDone] = useState<"not_me" | "opted_out" | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (LANGUAGES.includes(lang as Language) && !hasChosenLanguage()) {
      setLanguage(lang as Language, { persist: false });
    }
  }, [lang, setLanguage]);

  async function choose(reason: OptOutReason) {
    setBusy(reason);
    setError(null);
    try {
      const result = await optOutOfCandidateEmails(token, reason);
      setDone(result.status);
    } catch (err) {
      const gone = err instanceof ApiError && (err.status === 410 || err.status === 422);
      setError(gone ? t("portal.track.invalid") : getErrorMessage(err));
    } finally {
      setBusy(null);
    }
  }

  return (
    <AuthLayout>
      <PageMeta title={t("portal.emailSettings.title")} noindex />
      <AuthCard title={t("portal.emailSettings.title")} subtitle={t("portal.emailSettings.subtitle")}>
        {done ? (
          <AuthMessage type="success">
            {done === "not_me" ? t("portal.emailSettings.notMeDone") : t("portal.emailSettings.unsubscribed")}
          </AuthMessage>
        ) : (
          <div className="track-actions">
            {error && <AuthMessage type="error">{error}</AuthMessage>}
            <AuthButton
              type="button"
              variant="secondary"
              onClick={() => void choose("not_me")}
              loading={busy === "not_me"}
              disabled={busy !== null}
              fullWidth
            >
              {t("portal.emailSettings.notMe")}
            </AuthButton>
            <p className="field-hint">{t("portal.emailSettings.notMeHint")}</p>
            <AuthButton
              type="button"
              onClick={() => void choose("unsubscribe")}
              loading={busy === "unsubscribe"}
              disabled={busy !== null}
              fullWidth
            >
              {t("portal.emailSettings.unsubscribe")}
            </AuthButton>
            <p className="field-hint">{t("portal.emailSettings.unsubscribeHint")}</p>
          </div>
        )}
      </AuthCard>
    </AuthLayout>
  );
}
