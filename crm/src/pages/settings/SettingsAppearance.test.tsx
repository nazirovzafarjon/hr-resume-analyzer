import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen } from "@testing-library/react";
import SettingsPage from "./SettingsPage";
import ThemeToggle from "../../components/ui/ThemeToggle";
import { renderWithProviders } from "../../test/utils";
import type { UserProfile } from "../../types/user";

vi.mock("../../services/settingsService", () => ({
  getCurrentUser: vi.fn(),
  updateProfile: vi.fn(),
  uploadProfileImage: vi.fn(),
  removeProfileImage: vi.fn(),
  changePassword: vi.fn(),
  profileImageUrl: (path: string | null) => path,
  getAIUsage: vi.fn(() => Promise.reject(new Error("offline"))),
}));

import { getCurrentUser } from "../../services/settingsService";

const THEME_KEY = "resume-analyzer-theme";

function osPrefersDark(dark: boolean) {
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query: string) =>
      ({
        matches: dark && query.includes("dark"),
        media: query,
        onchange: null,
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
        addListener: () => undefined,
        removeListener: () => undefined,
        dispatchEvent: () => false,
      }) as MediaQueryList,
  );
}

/** Settings → Appearance card for a theme; its name starts with the theme's label. */
function themeCard(label: "Light" | "Dark" | "System") {
  return screen.getByRole("button", { name: new RegExp(`^${label}`) });
}

const isChecked = (card: HTMLElement) => card.querySelector("svg.lucide-check") !== null;

describe("Settings → Appearance next to the header toggle", () => {
  beforeEach(() => {
    localStorage.setItem("resume-analyzer-language", "en");
    vi.mocked(getCurrentUser).mockResolvedValue({
      id: 1,
      email: "hr@example.com",
      full_name: "Green",
      profile_image: null,
      has_password: true,
      is_email_verified: true,
      is_superuser: false,
      available_roles: ["user"],
      active_role: "user",
    } satisfies UserProfile);
  });

  it("still offers System, and both controls stay in sync", async () => {
    osPrefersDark(true);
    localStorage.setItem(THEME_KEY, "light");
    renderWithProviders(
      <>
        <ThemeToggle />
        <SettingsPage />
      </>,
      { path: "/settings?tab=appearance", pattern: "/settings" },
    );

    const toggle = await screen.findByRole("button", { name: "Switch to dark theme" });
    expect(isChecked(themeCard("Light"))).toBe(true);

    // Back to System: the dark OS now decides, and the header shows the moon.
    fireEvent.click(themeCard("System"));
    expect(localStorage.getItem(THEME_KEY)).toBe("system");
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    expect(toggle.getAttribute("aria-label")).toBe("Switch to light theme");
    expect(toggle.querySelector("svg.lucide-moon")).not.toBeNull();
    expect(isChecked(themeCard("System"))).toBe(true);

    // The header toggle replaces System with an explicit choice.
    fireEvent.click(toggle);
    expect(localStorage.getItem(THEME_KEY)).toBe("light");
    expect(isChecked(themeCard("System"))).toBe(false);
    expect(isChecked(themeCard("Light"))).toBe(true);
  });
});
