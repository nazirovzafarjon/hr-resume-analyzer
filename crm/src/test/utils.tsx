import type { ReactNode } from "react";
import {
  createMemoryRouter,
  MemoryRouter,
  Outlet,
  Route,
  RouterProvider,
  Routes,
  useLocation,
} from "react-router-dom";
import { render } from "@testing-library/react";
import { GoogleOAuthProvider } from "@react-oauth/google";
import { AuthProvider } from "../context/AuthContext";
import { CandidateAuthProvider } from "../context/CandidateAuthContext";
import { ThemeProvider } from "../contexts/ThemeContext";
import { LanguageProvider } from "../contexts/LanguageContext";
import { ToastProvider } from "../contexts/ToastContext";

function base64Url(value: string): string {
  return btoa(value).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/**
 * A structurally valid, *unsigned* JWT. The frontend only reads the payload
 * for display purposes, which is exactly what these tests exercise; the
 * backend would reject such a token.
 */
export function fakeJwt(payload: Record<string, unknown>): string {
  return [
    base64Url(JSON.stringify({ alg: "HS256", typ: "JWT" })),
    base64Url(JSON.stringify({ sub: "1", typ: "access", ...payload })),
    "signature",
  ].join(".");
}

/** Renders the current pathname so tests can assert redirects. */
export function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location">{location.pathname}</div>;
}

type Options = {
  path?: string | { pathname: string; state?: unknown };
  /** Route pattern for `ui` when it needs URL params (defaults to `path`). */
  pattern?: string;
  routes?: { path: string; element: ReactNode }[];
};

/** The app's providers, in the same order as App.tsx. */
function AppProviders({ children }: { children: ReactNode }) {
  return (
    <GoogleOAuthProvider clientId="test-client-id">
      <AuthProvider>
        <CandidateAuthProvider>
          <ThemeProvider>
            <LanguageProvider>
              <ToastProvider>{children}</ToastProvider>
            </LanguageProvider>
          </ThemeProvider>
        </CandidateAuthProvider>
      </AuthProvider>
    </GoogleOAuthProvider>
  );
}

function uiPathOf(path: NonNullable<Options["path"]>, pattern?: string): string {
  const currentPath = typeof path === "string" ? path : path.pathname;
  return pattern ?? currentPath.split("?")[0];
}

/**
 * Like `renderWithProviders`, inside a data router as the app uses
 * (App.tsx). Needed by pages with data-router hooks such as `useBlocker`
 * (hooks/useLeaveGuard). Also returns the router, so tests can navigate.
 */
export function renderInDataRouter(ui: ReactNode, { path = "/", pattern, routes = [] }: Options = {}) {
  const router = createMemoryRouter(
    [
      {
        element: (
          <AppProviders>
            <Outlet />
          </AppProviders>
        ),
        children: [
          { path: uiPathOf(path, pattern), element: ui },
          ...routes,
          { path: "*", element: <LocationProbe /> },
        ],
      },
    ],
    { initialEntries: [path] },
  );
  return { ...render(<RouterProvider router={router} />), router };
}

/** Render `ui` at `path` inside the app providers, plus extra routes. */
export function renderWithProviders(ui: ReactNode, { path = "/", pattern, routes = [] }: Options = {}) {
  const uiPath = uiPathOf(path, pattern);
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AppProviders>
        <Routes>
          <Route path={uiPath} element={ui} />
          {routes.map((route) => (
            <Route key={route.path} path={route.path} element={route.element} />
          ))}
          <Route path="*" element={<LocationProbe />} />
        </Routes>
      </AppProviders>
    </MemoryRouter>,
  );
}
