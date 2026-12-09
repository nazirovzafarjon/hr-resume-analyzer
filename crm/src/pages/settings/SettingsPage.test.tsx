import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import SettingsPage from "./SettingsPage";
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

import * as settingsService from "../../services/settingsService";

const profile: UserProfile = {
  id: 1,
  email: "hr@example.com",
  full_name: "Green",
  profile_image: null,
  has_password: true,
  is_email_verified: true,
  is_superuser: false,
  available_roles: ["user"],
  active_role: "user",
};

/** The inline banners on the profile card (toasts are rendered elsewhere). */
function cardBanners(container: HTMLElement): string[] {
  return Array.from(container.querySelectorAll(".page--settings .auth-message")).map(
    (el) => el.textContent ?? "",
  );
}

describe("SettingsPage: profile card feedback", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(settingsService.getCurrentUser).mockResolvedValue(profile);
  });

  it("shows one banner when a picture upload is followed by a save", async () => {
    vi.mocked(settingsService.uploadProfileImage).mockResolvedValue({
      ...profile,
      profile_image: "/uploads/profile/1.png",
    });
    vi.mocked(settingsService.updateProfile).mockResolvedValue({
      ...profile,
      profile_image: "/uploads/profile/1.png",
      full_name: "Green Team",
    });
    const { container } = renderWithProviders(<SettingsPage />, { path: "/settings" });
    await screen.findByLabelText(/Full Name/);

    const fileInput = container.querySelector<HTMLInputElement>('input[type="file"]')!;
    const file = new File(["png"], "me.png", { type: "image/png" });
    fireEvent.change(fileInput, { target: { files: [file] } });
    await waitFor(() => expect(cardBanners(container)).toEqual(["Profile picture updated"]));

    fireEvent.change(screen.getByLabelText(/Full Name/), { target: { value: "Green Team" } });
    fireEvent.click(screen.getByRole("button", { name: /Save changes/i }));
    await waitFor(() => expect(cardBanners(container)).toEqual(["Profile updated"]));
  });

  it("drops the save banner when the picture is removed afterwards", async () => {
    const withImage = { ...profile, profile_image: "/uploads/profile/1.png" };
    vi.mocked(settingsService.getCurrentUser).mockResolvedValue(withImage);
    vi.mocked(settingsService.updateProfile).mockResolvedValue(withImage);
    vi.mocked(settingsService.removeProfileImage).mockResolvedValue(profile);
    const { container } = renderWithProviders(<SettingsPage />, { path: "/settings" });
    await screen.findByLabelText(/Full Name/);

    fireEvent.click(screen.getByRole("button", { name: /Save changes/i }));
    await waitFor(() => expect(cardBanners(container)).toEqual(["Profile updated"]));

    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(cardBanners(container)).toEqual(["Profile picture removed"]));
  });
});
