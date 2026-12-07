import { createBrowserRouter, Outlet, RouterProvider, useSearchParams } from "react-router-dom";
import { GoogleOAuthProvider } from "@react-oauth/google";
import type { ReactNode } from "react";
import { AuthProvider } from "./context/AuthContext";
import { CandidateAuthProvider } from "./context/CandidateAuthContext";
import { ThemeProvider } from "./contexts/ThemeContext";
import { LanguageProvider } from "./contexts/LanguageContext";
import { ToastProvider } from "./contexts/ToastContext";
import { routes } from "./routes";
import ErrorBoundary from "./components/routing/ErrorBoundary";
import ScrollToTop from "./components/routing/ScrollToTop";
import Toaster from "./components/ui/Toaster";
import TopProgressBar from "./components/ui/TopProgressBar";
import NetworkStatus from "./components/ui/NetworkStatus";
import GoogleAuthCallback from "./components/auth/GoogleAuthCallback";
import { GOOGLE_AUTH_ENABLED, GOOGLE_CLIENT_ID } from "./auth/googleConfig";
import TelegramBackButton from "./telegram/TelegramBackButton";

/**
 * Mounts the Google OAuth provider only when a client id is configured.
 *
 * @react-oauth/google injects Google's GSI script on mount and immediately
 * calls initCodeClient()/initTokenClient(); Google's SDK throws when
 * client_id is empty or missing, which unmounts the whole render tree into a
 * blank screen. Skipping the provider (and therefore the script) entirely
 * keeps email/password auth working when Google is not configured.
 */
function GoogleOAuthGate({ children }: { children: ReactNode }) {
  if (!GOOGLE_AUTH_ENABLED) {
    return <>{children}</>;
  }
  return <GoogleOAuthProvider clientId={GOOGLE_CLIENT_ID}>{children}</GoogleOAuthProvider>;
}

/**
 * Renders the matched page. The primary OAuth callback is the
 * /oauth/callback route; this also catches a redirect URI that was
 * configured as the bare origin (http://localhost:5173/?code=... or
 * ?error=access_denied) and hands it to the same handler.
 */
function RouteOutlet() {
  const [searchParams] = useSearchParams();
  if (searchParams.get("code") || searchParams.get("error")) {
    return <GoogleAuthCallback />;
  }
  return <Outlet />;
}

/**
 * Root layout of every route: global error boundary → Google OAuth gate →
 * auth provider (HR) → candidate auth provider (Candidate Portal) → theme +
 * language + notifications → the matched page.
 *
 * <Toaster /> lives outside the page so every page (and the shell) can raise
 * notifications without owning any presentation. The same goes for the
 * global loading bar (<TopProgressBar />) and the offline banner.
 */
function AppShell() {
  return (
    <ErrorBoundary>
      <GoogleOAuthGate>
        <AuthProvider>
          <CandidateAuthProvider>
            <ThemeProvider>
              <LanguageProvider>
                <ToastProvider>
                  <TopProgressBar />
                  <ScrollToTop />
                  <RouteOutlet />
                  <TelegramBackButton />
                  <NetworkStatus />
                  <Toaster />
                </ToastProvider>
              </LanguageProvider>
            </ThemeProvider>
          </CandidateAuthProvider>
        </AuthProvider>
      </GoogleOAuthGate>
    </ErrorBoundary>
  );
}

/**
 * A data router (not <BrowserRouter>): pages with unsaved work can hold a
 * navigation and ask what to do with it first (`useBlocker`, see
 * hooks/useLeaveGuard). The shell is the root route, so the providers (which
 * navigate, e.g. on an expired session) live inside the router.
 */
const router = createBrowserRouter([{ element: <AppShell />, children: routes }]);

/** Root component. */
export default function App() {
  return <RouterProvider router={router} />;
}

