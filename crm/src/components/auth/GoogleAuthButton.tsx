import { useGoogleLogin } from "@react-oauth/google";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { loginWithGoogle } from "../../services/authService";
import { loginCandidateWithGoogle } from "../../services/candidatePortalService";
import { useAuth } from "../../context/AuthContext";
import { useCandidateAuth } from "../../context/CandidateAuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { getErrorMessage } from "../../utils/apiError";
import AuthMessage from "./AuthMessage";
import { isMiniApp } from "../../telegram/miniApp";
import { androidBrowserIntentUrl, isInAppBrowser } from "../../auth/inAppBrowser";
import { safeNext } from "../candidate/safeNext";
import {
  GOOGLE_AUTH_ENABLED,
  GOOGLE_AUTH_SCOPES,
  POPUP_FLOW_REDIRECT_URI,
} from "../../auth/googleConfig";

type GoogleAuthButtonProps = {
  /** Disabled while the email/password form is submitting. */
  disabled?: boolean;
  /** Role/portal target for this authentication flow (defaults to "hr"). */
  target?: "hr" | "candidate";
  /** Optional return URL for candidate login redirect. */
  next?: string | null;
  /** Text of the "or …" divider under the button (sign-in wording by default). */
  dividerLabel?: string;
};

/**
 * "Continue with Google" button (OAuth 2.0 authorization-code flow).
 *
 * Supports both HR/Admin and Candidate Portal authentication.
 */
export default function GoogleAuthButton({
  disabled = false,
  target = "hr",
  next,
  dividerLabel,
}: GoogleAuthButtonProps) {
  const { t } = useLanguage();
  // Google refuses OAuth inside embedded browsers such as Telegram's
  // (403 disallowed_useragent), so the Mini App offers email sign-in only.
  if (!GOOGLE_AUTH_ENABLED || isMiniApp()) {
    return null;
  }
  return (
    <>
      {isInAppBrowser() ? (
        <InAppBrowserNotice />
      ) : (
        <GoogleSignInButton disabled={disabled} target={target} next={next} />
      )}
      <div className="auth-divider" role="separator">
        {dividerLabel ?? t("auth.orSignInWithEmail")}
      </div>
    </>
  );
}

/**
 * Shown instead of the Google button inside Telegram/Instagram/… in-app
 * browsers, where Google blocks sign-in. Explains why and helps the person
 * continue in a real browser; email sign-in below keeps working.
 */
function InAppBrowserNotice() {
  const { t } = useLanguage();
  const [copied, setCopied] = useState(false);
  const intentUrl = androidBrowserIntentUrl(window.location.href, navigator.userAgent);

  async function copyLink() {
    try {
      await navigator.clipboard.writeText(window.location.href);
      setCopied(true);
    } catch {
      // Clipboard access can be denied inside a WebView; the hint above still
      // tells the person how to open the page in their browser.
    }
  }

  return (
    <div className="auth-inapp" role="note">
      <p className="auth-inapp__text">{t("auth.googleInAppBrowser.message")}</p>
      <div className="auth-inapp__actions">
        {intentUrl && (
          <a className="btn btn--google btn--block" href={intentUrl}>
            {t("auth.googleInAppBrowser.openBrowser")}
          </a>
        )}
        <button type="button" className="btn btn--google btn--block" onClick={copyLink}>
          {copied ? t("auth.googleInAppBrowser.copied") : t("auth.googleInAppBrowser.copyLink")}
        </button>
      </div>
    </div>
  );
}

function GoogleSignInButton({
  disabled,
  target = "hr",
  next,
}: {
  disabled: boolean;
  target?: "hr" | "candidate";
  next?: string | null;
}) {
  const navigate = useNavigate();
  const hrAuth = useAuth();
  const candidateAuth = useCandidateAuth();
  const { t } = useLanguage();
  const [error, setError] = useState<string | null>(null);

  const googleLogin = useGoogleLogin({
    flow: "auth-code",
    scope: GOOGLE_AUTH_SCOPES,
    overrideScope: true,
    onSuccess: async (response) => {
      try {
        if (target === "candidate") {
          const result = await loginCandidateWithGoogle(
            response.code,
            POPUP_FLOW_REDIRECT_URI,
          );
          candidateAuth.signIn(result, result.candidate);
          navigate(safeNext(next ?? null), { replace: true });
        } else {
          const tokens = await loginWithGoogle(
            response.code,
            POPUP_FLOW_REDIRECT_URI,
          );
          navigate(hrAuth.completeSignIn(tokens));
        }
      } catch (err) {
        setError(getErrorMessage(err));
      }
    },
    onError: (errorResponse) => {
      setError(errorResponse.error_description || t("auth.googleSignInFailed"));
    },
    onNonOAuthError: (nonOAuthError) => {
      setError(
        nonOAuthError.type === "popup_failed_to_open"
          ? t("auth.googlePopupBlocked")
          : t("auth.googleCancelled"),
      );
    },
  });

  return (
    <>
      {error && <AuthMessage type="error">{error}</AuthMessage>}
      <button
        type="button"
        className="btn btn--google btn--block"
        disabled={disabled}
        onClick={() => {
          setError(null);
          googleLogin();
        }}
      >
        <GoogleLogo />
        <span>{t("auth.continueWithGoogle")}</span>
      </button>
    </>
  );
}

/** Google "G" mark (four-colour), as in Google's sign-in branding guidelines. */
function GoogleLogo() {
  return (
    <svg
      className="google-logo"
      width="18"
      height="18"
      viewBox="0 0 48 48"
      aria-hidden="true"
      focusable="false"
    >
      <path
        fill="#EA4335"
        d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z"
      />
      <path
        fill="#4285F4"
        d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z"
      />
      <path
        fill="#FBBC05"
        d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z"
      />
      <path
        fill="#34A853"
        d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z"
      />
    </svg>
  );
}
