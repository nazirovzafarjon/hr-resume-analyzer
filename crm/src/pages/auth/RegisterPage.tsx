import { useState, useEffect, useRef, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import AuthLayout from "../../components/auth/AuthLayout";
import PageMeta from "../../components/seo/PageMeta";
import AuthCard from "../../components/auth/AuthCard";
import AuthRoleSwitch from "../../components/auth/AuthRoleSwitch";
import AuthInput from "../../components/auth/AuthInput";
import PasswordInput from "../../components/auth/PasswordInput";
import AuthButton from "../../components/auth/AuthButton";
import AuthMessage from "../../components/auth/AuthMessage";
import GoogleAuthButton from "../../components/auth/GoogleAuthButton";
import { SignUpLegalNote } from "../../components/legal/LegalLinks";
import PasswordRequirements from "../../components/auth/PasswordRequirements";
import Modal from "../../components/ui/Modal";
import { FULL_NAME_MAX_LENGTH } from "../../utils/validate";
import { useRegisterForm } from "../../hooks/useRegisterForm";
import { register, resendVerification } from "../../services/authService";
import { useLanguage } from "../../contexts/LanguageContext";
import { ApiError, getErrorMessage } from "../../utils/apiError";

const RESEND_COOLDOWN_SECONDS = 60;

const EMAIL_PLACEHOLDER = /\{{1,2}email\}{1,2}/;

/**
 * Renders a translated sentence with its `{email}` placeholder shown in bold.
 * Each language puts the address in its own place in the sentence, so the
 * whole sentence stays one translation key.
 */
function withBoldEmail(sentence: string, email: string): ReactNode {
  const [before, after = ""] = sentence.split(EMAIL_PLACEHOLDER);
  return (
    <>
      {before}
      <strong>{email}</strong>
      {after}
    </>
  );
}

/** /register — initiate two-phase HR registration. */
export default function RegisterPage() {
  const { t } = useLanguage();
  const navigate = useNavigate();
  const { values, field, isValid, validateForSubmit, formRef } = useRegisterForm();
  const [serverError, setServerError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  // Guards double submits even before React re-renders the disabled button.
  const submittingRef = useRef(false);

  // Two-phase verification modal state
  const [showVerifyModal, setShowVerifyModal] = useState(false);
  const [registeredEmail, setRegisteredEmail] = useState("");
  const [resending, setResending] = useState(false);
  const [resendCooldown, setResendCooldown] = useState(0);
  const [resendNotice, setResendNotice] = useState<string | null>(null);
  const [resendError, setResendError] = useState<string | null>(null);

  useEffect(() => {
    if (resendCooldown <= 0) return;
    const timer = window.setInterval(() => {
      setResendCooldown((prev) => (prev <= 1 ? 0 : prev - 1));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [resendCooldown]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submittingRef.current) return;
    if (!validateForSubmit()) return;

    submittingRef.current = true;
    setLoading(true);
    setServerError(null);
    const email = values.email.trim();
    try {
      const response = await register({
        full_name: values.fullName.trim(),
        email,
        password: values.password,
      });

      // Two-phase registration: zero tokens issued, open verification modal.
      // When the provider rejected the message the backend reports
      // verification_email_sent=false, so we must not claim it was sent.
      setRegisteredEmail(response.email || email);
      setResendError(
        response.verification_email_sent === false
          ? response.email_delivery_error || t("auth.emailDeliveryFailed")
          : null,
      );
      setShowVerifyModal(true);
      setResendCooldown(RESEND_COOLDOWN_SECONDS);
    } catch (error) {
      setServerError(
        error instanceof ApiError && error.message
          ? error.message
          : getErrorMessage(error)
      );
    } finally {
      submittingRef.current = false;
      setLoading(false);
    }
  }

  async function handleResendFromModal() {
    if (!registeredEmail) return;
    setResending(true);
    setResendNotice(null);
    setResendError(null);
    try {
      await resendVerification(registeredEmail);
      setResendNotice(t("auth.codeSent"));
      setResendCooldown(RESEND_COOLDOWN_SECONDS);
    } catch (err) {
      setResendError(
        err instanceof ApiError && err.message ? err.message : getErrorMessage(err)
      );
    } finally {
      setResending(false);
    }
  }

  return (
    <AuthLayout audience="hr">
      <PageMeta title={t("auth.register")} />
      <AuthCard
        header={<AuthRoleSwitch active="hr" mode="register" />}
        title={t("auth.register")}
        subtitle={t("auth.registerSubtitle")}
        footer={
          <>
            {t("auth.haveAccount")}{" "}
            <Link className="auth-link" to="/login">
              {t("auth.login")}
            </Link>
          </>
        }
      >
        {serverError && <AuthMessage type="error">{serverError}</AuthMessage>}
        {registeredEmail && !showVerifyModal && (
          <AuthMessage type="success">
            {t("auth.registerCheckEmail")}{" "}
            <button
              type="button"
              className="auth-link auth-link--button"
              onClick={() => setShowVerifyModal(true)}
            >
              {t("auth.reopenVerification")}
            </button>
          </AuthMessage>
        )}

        <SignUpLegalNote />

        <GoogleAuthButton disabled={loading} dividerLabel={t("auth.orContinueWithEmail")} />

        <form
          ref={formRef}
          className="auth-form"
          onSubmit={handleSubmit}
          noValidate
          aria-busy={loading || undefined}
        >
          <AuthInput
            {...field("fullName")}
            label={t("auth.name")}
            name="name"
            placeholder={t("auth.namePlaceholder")}
            autoComplete="name"
            maxLength={FULL_NAME_MAX_LENGTH}
            disabled={loading}
          />
          <AuthInput
            {...field("email")}
            label={t("auth.email")}
            type="email"
            name="email"
            placeholder="you@company.com"
            autoComplete="email"
            disabled={loading}
          />
          <PasswordInput
            {...field("password")}
            label={t("auth.password")}
            name="new-password"
            autoComplete="new-password"
            disabled={loading}
            description={(id) => <PasswordRequirements id={id} password={values.password} />}
          />
          <PasswordInput
            {...field("confirmPassword")}
            label={t("auth.confirmPassword")}
            name="confirm-password"
            autoComplete="new-password"
            disabled={loading}
          />
          <AuthButton loading={loading} inactive={!isValid} fullWidth>
            {loading ? t("auth.creatingAccount") : t("auth.register")}
          </AuthButton>
        </form>
      </AuthCard>

      {/* Two-Phase Registration Verification Modal */}
      <Modal
        open={showVerifyModal}
        title={t("auth.verifyEmailTitle")}
        onClose={() => setShowVerifyModal(false)}
        size="md"
      >
        <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-md)" }}>
          {resendNotice && <AuthMessage type="success">{resendNotice}</AuthMessage>}
          {resendError && <AuthMessage type="error">{resendError}</AuthMessage>}

          <p style={{ color: "var(--color-text-secondary)", lineHeight: 1.6, margin: 0 }}>
            {/* No params: keep {email} in the sentence so it can be bolded. */}
            {withBoldEmail(
              t(resendError ? "auth.verificationLinkNotSent" : "auth.verificationLinkSent"),
              registeredEmail,
            )}
          </p>

          <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)", marginTop: "var(--space-sm)" }}>
            <AuthButton
              type="button"
              variant="secondary"
              fullWidth
              loading={resending}
              disabled={resendCooldown > 0 || resending}
              onClick={handleResendFromModal}
            >
              {resendCooldown > 0
                ? `${t("auth.resendCode")} (${resendCooldown})`
                : t("auth.resendCode")}
            </AuthButton>

            <AuthButton
              type="button"
              variant="secondary"
              fullWidth
              onClick={() => {
                setShowVerifyModal(false);
                navigate("/verify-email", { state: { email: registeredEmail } });
              }}
            >
              {t("auth.manualVerifyOption")}
            </AuthButton>

            <p style={{ textAlign: "center", margin: "var(--space-xs) 0 0", fontSize: "14px" }}>
              <Link className="auth-link" to="/login">
                {t("auth.backToSignIn")}
              </Link>
            </p>
          </div>
        </div>
      </Modal>
    </AuthLayout>
  );
}
