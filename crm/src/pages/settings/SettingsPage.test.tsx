import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import SettingsPage from "./SettingsPage";
import { fakeJwt, renderWithProviders } from "../../test/utils";
import { getToken, saveTokens } from "../../auth/tokenStorage";
import type { UserProfile } from "../../types/user";

vi.mock("../../services/settingsService", () => ({
  getCurrentUser: vi.fn(),
  updateProfile: vi.fn(),
  uploadProfileImage: vi.fn(),
  removeProfileImage: vi.fn(),
  changePassword: vi.fn(),
  deleteAccount: vi.fn(),
  confirmEmailChange: vi.fn(),
  cancelEmailChange: vi.fn(),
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

describe("SettingsPage: changing the email", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(settingsService.getCurrentUser).mockResolvedValue(profile);
  });

  it("asks for the current password and sends it with the new email", async () => {
    vi.mocked(settingsService.updateProfile).mockResolvedValue({
      ...profile,
      pending_email: "new@example.com",
    });
    renderWithProviders(<SettingsPage />, { path: "/settings" });
    const email = await screen.findByLabelText(/^Email/);
    expect(screen.queryByLabelText(/Current password \(needed/)).toBeNull();

    fireEvent.change(email, { target: { value: "new@example.com" } });
    fireEvent.click(screen.getByRole("button", { name: /Save changes/i }));
    expect(await screen.findByText("Password is required.")).toBeTruthy();
    expect(settingsService.updateProfile).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText(/Current password \(needed/), {
      target: { value: "StrongPass123" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Save changes/i }));
    await waitFor(() =>
      expect(settingsService.updateProfile).toHaveBeenCalledWith({
        full_name: "Green",
        email: "new@example.com",
        current_password: "StrongPass123",
      }),
    );
  });

  it("keeps this device signed in with the pair the confirmation returns", async () => {
    const access = fakeJwt({ role: "user", email_verified: true });
    vi.mocked(settingsService.getCurrentUser).mockResolvedValue({
      ...profile,
      pending_email: "new@example.com",
    });
    vi.mocked(settingsService.confirmEmailChange).mockResolvedValue({
      ...profile,
      email: "new@example.com",
      pending_email: null,
      access_token: access,
      refresh_token: null,
      token_type: "bearer",
      active_role: "user",
    });
    renderWithProviders(<SettingsPage />, { path: "/settings" });
    fireEvent.change(await screen.findByLabelText("Code from the email"), {
      target: { value: "123456" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm email" }));
    await waitFor(() => expect(getToken()).toBe(access));
  });

  it("tells a Google-only account to add a password first", async () => {
    vi.mocked(settingsService.getCurrentUser).mockResolvedValue({ ...profile, has_password: false });
    renderWithProviders(<SettingsPage />, { path: "/settings" });
    fireEvent.change(await screen.findByLabelText(/^Email/), {
      target: { value: "new@example.com" },
    });
    expect(screen.getByText(/has no password yet/)).toBeTruthy();
  });
});

describe("SettingsPage: delete account", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(settingsService.getCurrentUser).mockResolvedValue(profile);
  });

  it("deletes only after the password and the confirmation, then signs out", async () => {
    saveTokens(fakeJwt({ role: "user" }), null);
    vi.mocked(settingsService.deleteAccount).mockResolvedValue(undefined);
    renderWithProviders(<SettingsPage />, { path: "/settings?tab=security", pattern: "/settings" });

    const open = await screen.findByRole("button", { name: "Delete my account" });
    fireEvent.click(open);
    expect(screen.queryByRole("dialog")).toBeNull();

    const passwords = screen.getAllByLabelText(/Current password/i, { selector: "input" });
    fireEvent.change(passwords[passwords.length - 1], { target: { value: "secret-pass" } });
    fireEvent.click(open);
    expect(settingsService.deleteAccount).not.toHaveBeenCalled();

    fireEvent.click(await screen.findByRole("button", { name: "Yes, delete" }));
    await waitFor(() => expect(settingsService.deleteAccount).toHaveBeenCalledWith("secret-pass"));
    await waitFor(() => expect(getToken()).toBeNull());
  });

  it("is not offered to an administrator", async () => {
    vi.mocked(settingsService.getCurrentUser).mockResolvedValue({ ...profile, is_superuser: true });
    renderWithProviders(<SettingsPage />, { path: "/settings?tab=security", pattern: "/settings" });

    await screen.findByRole("button", { name: /Change password/i });
    expect(screen.queryByRole("button", { name: "Delete my account" })).toBeNull();
  });
});
