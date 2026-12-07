import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import AuthLayout from "./AuthLayout";
import AuthCard from "./AuthCard";
import AuthMessage from "./AuthMessage";
import BrandLoader from "../ui/BrandLoader";
import { loginWithGoogle } from "../../services/authService";
import { useAuth } from "../../context/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { getErrorMessage } from "../../utils/apiError";
import { GOOGLE_REDIRECT_URI } from "../../auth/googleConfig";

/**
 * Why the sign-in stopped. Kept as a kind (translated at render time, so it
 * follows the language even when translations finish loading later), plus
 * the backend's message for a rejected exchange.
 */
type Failure =
  | { kind: "cancelled" }
  | { kind: "failed" }
  | { kind: "missingCode" }
  | { kind: "server"; error: unknown };

/**
 * OAuth callback page (route: /oauth/callback, also reached when the redirect
 * URI is the bare origin with ?code=... or ?error=...).
 *
 * It reads the one-time authorization ``code`` (or an ``error``) from the URL,
 * exchanges the code server-side, stores the JWT via AuthContext and navigates
 * to the dashboard. Every path renders a fallback UI instead of throwing, so a
 * missing, invalid, already-used code or a denied consent can never crash the
 * app into a blank screen.
 *
 * Only our own messages are shown for an OAuth error: the URL's
 * `error_description` is never rendered, or anyone could send a link that
 * prints their text on a YolLab page (content spoofing).
 */
export default function GoogleAuthCallback() {
  const navigate = useNavigate();
  const { completeSignIn } = useAuth();
  const { t } = useLanguage();
  const [failure, setFailure] = useState<Failure | null>(null);
  // StrictMode double-invokes effects in development; run the exchange exactly
  // once per mount because an authorization code is single-use.
  const processedRef = useRef(false);

  useEffect(() => {
    if (processedRef.current) return;
    processedRef.current = true;

    const params = new URLSearchParams(window.location.search);
    const oauthError = params.get("error");
    const code = params.get("code");

    if (oauthError) {
      // Google lands here with ?error=access_denied when the user closes the
      // consent screen; any other code is a generic failure.
      setFailure({ kind: oauthError === "access_denied" ? "cancelled" : "failed" });
      return;
    }
    if (!code) {
      setFailure({ kind: "missingCode" });
      return;
    }
    // Bind the narrowed value once: closures do not keep the `string | null`
    // narrowing of the original const, and the code is single-use anyway.
    const authorizationCode = code;

    // Drop the single-use code from the URL immediately, so a refresh or a
    // shared link can never replay it. Wrapped: some browsers/embeds restrict
    // history manipulation (the exchange still runs).
    try {
      window.history.replaceState(null, "", window.location.pathname);
    } catch {
      /* history manipulation blocked - ignore, the code still works once */
    }

    async function exchange() {
      try {
        // The redirect flow binds the code to the configured callback URL —
        // send it so the backend's token exchange matches exactly.
        const response = await loginWithGoogle(authorizationCode, GOOGLE_REDIRECT_URI);
        // Straight into the workspace, or to the workspace choice.
        navigate(completeSignIn(response), { replace: true });
      } catch (err) {
        setFailure({ kind: "server", error: err });
      }
    }

    exchange();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (failure === null) {
    return (
      <AuthLayout>
        <AuthCard title={t("auth.googleCallback.title")} subtitle={t("auth.googleCallback.subtitle")}>
          <div className="auth-callback-loader">
            <BrandLoader label={t("auth.googleCallback.verifying")} />
          </div>
        </AuthCard>
      </AuthLayout>
    );
  }

  const message =
    failure.kind === "cancelled"
      ? t("auth.googleCancelled")
      : failure.kind === "missingCode"
        ? t("auth.googleCallback.missingCode")
        : failure.kind === "server"
          ? getErrorMessage(failure.error, t("auth.googleSignInFailed"))
          : t("auth.googleSignInFailed");

  return (
    <AuthLayout>
      <AuthCard title={t("auth.googleCallback.failedTitle")} subtitle={t("auth.googleCallback.failedSubtitle")}>
        <AuthMessage type="error">{message}</AuthMessage>
        <p className="auth-forgot">
          <Link className="auth-link" to="/login">
            {t("auth.backToSignIn")}
          </Link>
        </p>
      </AuthCard>
    </AuthLayout>
  );
}
