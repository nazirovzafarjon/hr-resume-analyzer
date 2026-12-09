import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import Header from "./Header";
import { getRefreshToken, getToken, saveTokens } from "../../auth/tokenStorage";
import { invalidateCurrentUser } from "../../hooks/useCurrentUser";
import { fakeJwt, renderWithProviders } from "../../test/utils";
import type { Language } from "../../contexts/languages";
import type { SessionRole } from "../../types/auth";
import type { UserProfile } from "../../types/user";

vi.mock("../../services/settingsService", () => ({
  getCurrentUser: vi.fn(),
  profileImageUrl: (path: string | null) => path,
  // The AI limit pill in the header: no answer, so it stays hidden.
  getAIUsage: vi.fn(() => Promise.reject(new Error("offline"))),
}));
vi.mock("../../services/authService", () => ({
  logout: vi.fn(),
  switchRole: vi.fn(),
}));
vi.mock("../../services/notificationsService", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../services/notificationsService")>()),
  fetchNotificationSummary: vi.fn(),
  markNotificationRead: vi.fn(),
  markAllNotificationsRead: vi.fn(),
}));

import { getCurrentUser } from "../../services/settingsService";
import { logout } from "../../services/authService";
import { fetchNotificationSummary } from "../../services/notificationsService";
import { resetNotifications } from "../../hooks/useNotifications";

beforeEach(() => {
  resetNotifications();
  vi.mocked(fetchNotificationSummary).mockReset();
  vi.mocked(fetchNotificationSummary).mockResolvedValue({
    new_applications_count: 0,
    upcoming_interviews_count: 0,
    unread_count: 3,
    has_more: false,
    notifications: [],
  });
});

const EMAIL = "dilnoza.karimova@example.com";

function user(overrides: Partial<UserProfile> = {}): UserProfile {
  return {
    id: 7,
    email: EMAIL,
    full_name: "Dilnoza Karimova",
    profile_image: null,
    has_password: true,
    is_email_verified: true,
    is_superuser: false,
    available_roles: ["user"],
    active_role: "user",
    ...overrides,
  };
}

function signIn(role: SessionRole = "user") {
  saveTokens(fakeJwt({ role }), "refresh-token");
}

function renderHeader(variant: "hr" | "admin" = "hr") {
  return renderWithProviders(
    <Header onMenuClick={vi.fn()} onOpenPalette={vi.fn()} title="Dashboard" variant={variant} />,
    { path: "/dashboard" },
  );
}

/** The account button, once the profile has loaded and translations are in. */
function findProfileButton(name: string) {
  return screen.findByRole("button", { name: new RegExp(`^(?!shell\\.).+: ${name}$`) });
}

function menuItems(): string[] {
  return within(screen.getByRole("menu"))
    .getAllByRole("menuitem")
    .map((item) => item.textContent ?? "");
}

describe("Header profile", () => {
  beforeEach(() => {
    invalidateCurrentUser();
    vi.mocked(getCurrentUser).mockReset();
    vi.mocked(logout).mockReset();
    localStorage.setItem("resume-analyzer-language", "en");
    signIn();
  });

  it("shows the avatar and name but never the email", async () => {
    vi.mocked(getCurrentUser).mockResolvedValue(user());
    const { container } = renderHeader();

    const button = await findProfileButton("Dilnoza Karimova");
    expect(button.querySelector(".header-avatar")?.textContent).toBe("DK");
    expect(within(button).getByText("Dilnoza Karimova")).not.toBeNull();
    expect(button.querySelector(".header-caret")).not.toBeNull();
    expect(button.getAttribute("title")).toBe("Dilnoza Karimova");
    expect(container.innerHTML).not.toContain(EMAIL);
    expect(document.body.innerHTML).not.toContain(EMAIL);
  });

  it("shows the uploaded picture as the avatar", async () => {
    vi.mocked(getCurrentUser).mockResolvedValue(user({ profile_image: "/uploads/profile/7.png" }));
    renderHeader();

    const button = await findProfileButton("Dilnoza Karimova");
    await waitFor(() =>
      expect(button.querySelector(".header-avatar img")?.getAttribute("src")).toBe("/uploads/profile/7.png"),
    );
    expect(button.querySelector(".header-avatar img")?.getAttribute("alt")).toBe("");
  });

  it("falls back to a neutral name when the profile has none", async () => {
    vi.mocked(getCurrentUser).mockResolvedValue(user({ full_name: "" }));
    renderHeader();

    const button = await findProfileButton("HR user");
    expect(button.querySelector(".header-avatar")?.textContent).toBe("HU");
    expect(button.querySelector(".header-avatar img")).toBeNull();
  });

  it("falls back to a neutral name when the profile cannot be loaded", async () => {
    vi.mocked(getCurrentUser).mockRejectedValue(new Error("offline"));
    renderHeader();

    expect(await findProfileButton("HR user")).not.toBeNull();
  });

  it("renders a hostile name as plain text", async () => {
    const name = '<img src=x onerror="alert(1)">';
    vi.mocked(getCurrentUser).mockResolvedValue(user({ full_name: name }));
    const { container } = renderHeader();

    const button = await screen.findByTitle(name);
    expect(button.querySelector(".header-profile-name")?.textContent).toBe(name);
    expect(container.querySelector('img[src="x"]')).toBeNull();
  });

  it("opens the account menu and goes to Settings", async () => {
    vi.mocked(getCurrentUser).mockResolvedValue(user());
    renderHeader();

    fireEvent.click(await findProfileButton("Dilnoza Karimova"));
    expect(menuItems()).toEqual(["Profile", "Settings", "Log Out"]);

    fireEvent.click(screen.getByRole("menuitem", { name: "Settings" }));
    expect((await screen.findByTestId("location")).textContent).toBe("/settings");
  });

  it("logs out: revokes the session, clears the tokens and goes to /login", async () => {
    vi.mocked(getCurrentUser).mockResolvedValue(user());
    vi.mocked(logout).mockResolvedValue(undefined);
    renderHeader();

    fireEvent.click(await findProfileButton("Dilnoza Karimova"));
    fireEvent.click(screen.getByRole("menuitem", { name: "Log Out" }));

    expect((await screen.findByTestId("location")).textContent).toBe("/login");
    expect(logout).toHaveBeenCalledWith("refresh-token");
    expect(getToken()).toBeNull();
    expect(getRefreshToken()).toBeNull();
  });

  it("offers the admin console only to an admin session", async () => {
    vi.mocked(getCurrentUser).mockResolvedValue(
      user({ is_superuser: true, available_roles: ["user", "admin"], active_role: "admin" }),
    );
    signIn("admin");
    renderHeader();

    fireEvent.click(await findProfileButton("Dilnoza Karimova"));
    await waitFor(() => expect(menuItems()).toContain("Admin panel"));
  });

  it("does not offer the admin console to a regular account", async () => {
    vi.mocked(getCurrentUser).mockResolvedValue(user());
    renderHeader();

    fireEvent.click(await findProfileButton("Dilnoza Karimova"));
    expect(menuItems()).not.toContain("Admin panel");
  });
});

describe("Header controls together", () => {
  beforeEach(() => {
    invalidateCurrentUser();
    vi.mocked(getCurrentUser).mockReset();
    vi.mocked(getCurrentUser).mockResolvedValue(user());
    signIn();
  });

  it("puts theme, language, notifications and profile in that order", async () => {
    localStorage.setItem("resume-analyzer-language", "en");
    const { container } = renderHeader();
    await findProfileButton("Dilnoza Karimova");

    const actions = container.querySelector(".header-actions")!;
    const order = Array.from(actions.querySelectorAll("button")).map((button) =>
      button.classList.contains("theme-toggle")
        ? "theme"
        : button.classList.contains("language-selector-trigger")
          ? "language"
          : button.classList.contains("header-bell")
            ? "notifications"
            : button.classList.contains("header-profile-trigger")
              ? "profile"
              : "other",
    );
    expect(order).toEqual(["theme", "language", "notifications", "profile"]);
  });

  it("has no notification bell in the admin console", async () => {
    signIn("admin");
    const { container } = renderHeader("admin");
    await findProfileButton("Dilnoza Karimova");
    expect(container.querySelector(".header-bell")).toBeNull();
    expect(fetchNotificationSummary).not.toHaveBeenCalled();
  });

  it("keeps one menu open at a time", async () => {
    localStorage.setItem("resume-analyzer-language", "en");
    renderHeader();
    const profile = await findProfileButton("Dilnoza Karimova");
    const language = screen.getByRole("button", { name: "Select language: English (EN)" });

    fireEvent.click(language);
    expect(screen.getAllByRole("menu")).toHaveLength(1);
    expect(screen.getAllByRole("menuitemradio")).toHaveLength(4);

    // A real click starts with mousedown, which closes the open menu.
    fireEvent.mouseDown(profile);
    fireEvent.click(profile);

    expect(screen.getAllByRole("menu")).toHaveLength(1);
    expect(screen.queryAllByRole("menuitemradio")).toHaveLength(0);
    expect(menuItems()).toContain("Log Out");
    expect(language.getAttribute("aria-expanded")).toBe("false");
  });

  const cases: { language: Language; theme: "light" | "dark"; themeLabel: string; languageLabel: string; account: string }[] = [
    { language: "uz", theme: "light", themeLabel: "Qorong'u mavzuga o'tish", languageLabel: "Tilni tanlash: O'zbekcha (UZ)", account: "Hisob" },
    { language: "kiril", theme: "dark", themeLabel: "Ёруғ мавзуга ўтиш", languageLabel: "Тилни танлаш: Ўзбекча (ЎЗ)", account: "Ҳисоб" },
    { language: "ru", theme: "dark", themeLabel: "Включить светлую тему", languageLabel: "Выбрать язык: Русский (RU)", account: "Аккаунт" },
    { language: "en", theme: "light", themeLabel: "Switch to dark theme", languageLabel: "Select language: English (EN)", account: "Account" },
  ];

  it.each(cases)("is fully translated in $language ($theme theme)", async ({ language, theme, themeLabel, languageLabel, account }) => {
    localStorage.setItem("resume-analyzer-language", language);
    localStorage.setItem("resume-analyzer-theme", theme);
    const { container } = renderHeader();

    const profile = await screen.findByRole("button", { name: `${account}: Dilnoza Karimova` });
    const themeButton = screen.getByRole("button", { name: themeLabel });
    expect(themeButton.querySelector(theme === "dark" ? "svg.lucide-moon" : "svg.lucide-sun")).not.toBeNull();
    expect(screen.getByRole("button", { name: languageLabel })).not.toBeNull();
    expect(document.documentElement.getAttribute("data-theme")).toBe(theme);

    fireEvent.click(profile);
    // No raw translation keys anywhere in the bar or its open menu.
    const text = `${container.textContent} ${screen.getByRole("menu").textContent}`;
    const labels = Array.from(container.querySelectorAll("[aria-label]"), (el) => el.getAttribute("aria-label"));
    for (const value of [text, ...labels]) {
      expect(value).not.toMatch(/\b(shell|appearance|palette|workspace|auth|nav|notificationCenter)\.[a-zA-Z]/);
    }
  });
});
