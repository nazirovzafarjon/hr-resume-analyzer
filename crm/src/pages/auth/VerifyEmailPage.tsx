import { useEffect, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import AuthLayout from "../../components/auth/AuthLayout";
import AuthCard from "../../components/auth/AuthCard";
import AuthInput from "../../components/auth/AuthInput";
import AuthButton from "../../components/auth/AuthButton";
import AuthMessage from "../../components/auth/AuthMessage";
import ConfirmPasswordFields from "../../components/auth/ConfirmPasswordFields";
import OtpInput from "../../components/auth/OtpInput";
import PageMeta from "../../components/seo/PageMeta";
import { useAuth } from "../../context/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { resendVerification, verifyEmail } from "../../services/authService";
import { ApiError, getErrorMessage, isPasswordRequired } from "../../utils/apiError";
import { PASSWORD_MIN_LENGTH, isValidEmail } from "../../utils/validate";

/** Seconds the resend button stays disabled after a successful send. */
const RESEND_COOLDOWN_SECONDS = 60;
const CODE_LENGTH = 6;
/** Stands in for the translated "couldn't send the email" notice until render. */
const DELIVERY_FAILED = Symbol("emailDeliveryFailed");

/**
 * /verify-email — the HR email-verification screen.
 *
 * Supports two flows:
 * 1. Verification link token (?token=...): Renders explicit confirmation view ("It's me").
 * 2. 6-digit OTP code input: User enters the emailed code to complete account verification.
 */
export default function VerifyEmailPage() {
  const { t } = useLanguage();
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const token = searchParams.get("token");
  const { completeSignIn } = useAuth();

  const navState = location.state as {
    email?: string;
    emailDeliveryFailed?: boolean;
    emailDeliveryError?: string | null;
  } | null;

  const initialEmail = navState?.email ?? "";
  const [email, setEmail] = useState(initialEmail);
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | typeof DELIVERY_FAILED | null>(
    navState?.emailDeliveryFailed
      ? navState.emailDeliveryError || DELIVERY_FAILED
      : null,
  );
  // Translated at render, not in useState: on a reload the catalogs are
  // still loading during the first render.
  const errorText = error === DELIVERY_FAILED ? t("auth.emailDeliveryFailed") : error;
  const [notice, setNotice] = useState<string | null>(null);
  const [verifying, setVerifying] = useState(false);
  const [resending, setResending] = useState(false);
  const [cooldown, setCooldown] = useState(0);
  // Set once the backend asks for it: this browser did not start the sign-up.
  const [needsPassword, setNeedsPassword] = useState(false);
  const [password, setPassword] = useState("");
  const passwordMissing = needsPassword && password.length < PASSWORD_MIN_LENGTH;

  useEffect(() => {
    if (cooldown <= 0) return;
    const id = window.setInterval(() => {
      setCooldown((value) => (value <= 1 ? 0 : value - 1));
    }, 1000);
    return () => window.clearInterval(id);
  }, [cooldown]);

  async function handleConfirmLink() {
    if (!token || passwordMissing) return;
    setError(null);
    setVerifying(true);
    try {
      const result = await verifyEmail(needsPassword ? { token, password } : { token });
      navigate(completeSignIn(result), { replace: true });
    } catch (err) {
      if (isPasswordRequired(err)) {
        setNeedsPassword(true);
        return;
      }
      setError(
        err instanceof ApiError && err.status === 400
          ? err.message || t("auth.verificationLinkInvalid")
          : getErrorMessage(err),
      );
    } finally {
      setVerifying(false);
    }
  }

  async function handleSubmitOtp(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setNotice(null);
    if (!isValidEmail(email)) {
      setError(t("auth.invalidEmail"));
      return;
    }
    if (code.length !== CODE_LENGTH) {
      setError(t("auth.invalidCode"));
      return;
    }
    if (passwordMissing) return;
    setVerifying(true);
    try {
      const result = needsPassword
        ? await verifyEmail({ email: email.trim(), code, password })
        : await verifyEmail(email.trim(), code);
      navigate(completeSignIn(result), { replace: true });
    } catch (err) {
      if (isPasswordRequired(err)) {
        setNeedsPassword(true);
        return;
      }
      setError(
        err instanceof ApiError && err.status === 400
          ? err.message || t("auth.invalidCode")
          : getErrorMessage(err),
      );
    } finally {
      setVerifying(false);
    }
  }

  async function handleResend() {
    setError(null);
    setNotice(null);
    if (!isValidEmail(email)) {
      setError(t("auth.invalidEmail"));
      return;
    }
    setResending(true);
    try {
      await resendVerification(email.trim());
      setNotice(t("auth.codeSent"));
      setCooldown(RESEND_COOLDOWN_SECONDS);
    } catch (err) {
      setError(
        err instanceof ApiError && err.message
          ? err.message
          : getErrorMessage(err),
      );
    } finally {
      setResending(false);
    }
  }

  // Token-based link verification UI
  if (token) {
    return (
      <AuthLayout>
        <PageMeta title={t("auth.confirmEmailTitle")} />
        <AuthCard
          title={t("auth.confirmEmailTitle")}
          subtitle={t("auth.confirmEmailSubtitle")}
        >
          {errorText && <AuthMessage type="error">{errorText}</AuthMessage>}

          <form
            style={{ display: "flex", flexDirection: "column", gap: "var(--space-md)", marginTop: "var(--space-md)" }}
            onSubmit={(event) => {
              event.preventDefault();
              void handleConfirmLink();
            }}
            noValidate
          >
            {needsPassword ? (
              <ConfirmPasswordFields value={password} onChange={setPassword} disabled={verifying} />
            ) : (
              <p style={{ color: "var(--color-text-secondary)", lineHeight: 1.6, margin: 0 }}>
                {t("auth.confirmLinkScannerNotice")}
              </p>
            )}

            <AuthButton loading={verifying} fullWidth disabled={passwordMissing}>
              {verifying
                ? t("common.loading")
                : t("auth.confirmItsMeButton")}
            </AuthButton>

            <p className="auth-forgot" style={{ textAlign: "center", marginTop: "var(--space-sm)" }}>
              <Link className="auth-link" to="/login">
                {t("auth.backToSignIn")}
              </Link>
            </p>
          </form>
        </AuthCard>
      </AuthLayout>
    );
  }

  // OTP code verification UI
  return (
    <AuthLayout>
      <PageMeta title={t("auth.otpTitle")} />
      <AuthCard title={t("auth.otpTitle")} subtitle={t("auth.otpSubtitle")}>
        {errorText && <AuthMessage type="error">{errorText}</AuthMessage>}
        {notice && <AuthMessage type="success">{notice}</AuthMessage>}

        <form className="auth-form" onSubmit={handleSubmitOtp} noValidate>
          <AuthInput
            label={t("auth.email")}
            type="email"
            value={email}
            onChange={setEmail}
            placeholder="you@company.com"
            autoComplete="email"
            disabled={verifying || Boolean(initialEmail)}
          />
          <OtpInput
            value={code}
            onChange={setCode}
            length={CODE_LENGTH}
            disabled={verifying}
            autoFocus
            label={t("auth.otpTitle")}
          />
          {needsPassword && (
            <ConfirmPasswordFields value={password} onChange={setPassword} disabled={verifying} />
          )}
          <div style={{ marginTop: "var(--space-xs)" }}>
            <AuthButton loading={verifying} fullWidth disabled={code.length !== CODE_LENGTH || passwordMissing}>
              {t("auth.verifyEmailButton")}
            </AuthButton>
          </div>
        </form>

        <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)", marginTop: "var(--space-md)" }}>
          <AuthButton
            type="button"
            variant="secondary"
            fullWidth
            loading={resending}
            disabled={cooldown > 0 || resending}
            onClick={handleResend}
          >
            {cooldown > 0
              ? `${t("auth.resendCode")} (${cooldown})`
              : t("auth.resendCode")}
          </AuthButton>
        </div>

        <p className="auth-forgot">
          <Link className="auth-link" to="/login">
            {t("auth.backToSignIn")}
          </Link>
        </p>
      </AuthCard>
    </AuthLayout>
  );
}
