import { useRef, useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router-dom";
import AuthLayout from "../../../components/auth/AuthLayout";
import AuthCard from "../../../components/auth/AuthCard";
import AuthRoleSwitch from "../../../components/auth/AuthRoleSwitch";
import AuthInput from "../../../components/auth/AuthInput";
import PasswordInput from "../../../components/auth/PasswordInput";
import AuthButton from "../../../components/auth/AuthButton";
import AuthMessage from "../../../components/auth/AuthMessage";
import GoogleAuthButton from "../../../components/auth/GoogleAuthButton";
import { SignUpLegalNote } from "../../../components/legal/LegalLinks";
import PageMeta from "../../../components/seo/PageMeta";
import { safeNext } from "../../../components/candidate/safeNext";
import { useCandidateAuth } from "../../../context/CandidateAuthContext";
import { useLanguage } from "../../../contexts/LanguageContext";
import { registerCandidate } from "../../../services/candidatePortalService";
import { getErrorMessage } from "../../../utils/apiError";
import { FULL_NAME_MAX_LENGTH } from "../../../utils/validate";
import { useRegisterForm } from "../../../hooks/useRegisterForm";
import PasswordRequirements from "../../../components/auth/PasswordRequirements";

/** /candidate/register — create a Candidate Portal account. */
export default function CandidateRegisterPage() {
  const { t } = useLanguage();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const next = searchParams.get("next");
  const { isAuthenticated, signIn } = useCandidateAuth();

  const { values, field, isValid, validateForSubmit, formRef } = useRegisterForm();
  const [serverError, setServerError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const submittingRef = useRef(false);

  if (isAuthenticated) return <Navigate to={safeNext(next)} replace />;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submittingRef.current) return;
    if (!validateForSubmit()) return;
    submittingRef.current = true;
    setLoading(true);
    setServerError(null);
    const email = values.email.trim();
    try {
      const result = await registerCandidate({
        full_name: values.fullName.trim(),
        email,
        password: values.password,
      });
      signIn(result, result.candidate);
      // A fresh candidate must confirm their email before the portal is usable.
      if (result.candidate.is_email_verified === false) {
        navigate("/candidate/verify-email", {
          replace: true,
          state: { email },
        });
        return;
      }
      navigate(safeNext(next), { replace: true });
    } catch (error) {
      setServerError(getErrorMessage(error));
    } finally {
      submittingRef.current = false;
      setLoading(false);
    }
  }

  const loginLink = `/candidate/login${next ? `?next=${encodeURIComponent(next)}` : ""}`;

  return (
    <AuthLayout audience="candidate">
      <PageMeta title={t("portal.auth.registerTitle")} />
      <AuthCard
        header={<AuthRoleSwitch active="candidate" mode="register" next={next} />}
        title={t("portal.auth.registerTitle")}
        subtitle={t("portal.auth.registerSubtitle")}
        footer={
          <>
            {t("portal.auth.haveAccount")}{" "}
            <Link className="auth-link" to={loginLink}>
              {t("portal.auth.signIn")}
            </Link>
          </>
        }
      >
        {serverError && <AuthMessage type="error">{serverError}</AuthMessage>}

        <SignUpLegalNote />

        <GoogleAuthButton
          target="candidate"
          next={next}
          disabled={loading}
          dividerLabel={t("auth.orContinueWithEmail")}
        />

        <form
          ref={formRef}
          className="auth-form"
          onSubmit={handleSubmit}
          noValidate
          aria-busy={loading || undefined}
        >
          <AuthInput
            {...field("fullName")}
            label={t("portal.profile.fullName")}
            name="name"
            autoComplete="name"
            maxLength={FULL_NAME_MAX_LENGTH}
            disabled={loading}
          />
          <AuthInput
            {...field("email")}
            label={t("auth.email")}
            type="email"
            name="email"
            placeholder="you@example.com"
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
            {loading ? t("auth.creatingAccount") : t("portal.auth.createAccount")}
          </AuthButton>
        </form>
      </AuthCard>
    </AuthLayout>
  );
}
