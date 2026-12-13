import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import Sidebar from "./Sidebar";
import { saveTokens } from "../../auth/tokenStorage";
import { invalidateCurrentUser } from "../../hooks/useCurrentUser";
import { fakeJwt, renderWithProviders } from "../../test/utils";
import type { SessionRole } from "../../types/auth";
import type { UserProfile } from "../../types/user";

vi.mock("../../services/settingsService", () => ({ getCurrentUser: vi.fn() }));
vi.mock("../../services/authService", () => ({ switchRole: vi.fn() }));
vi.mock("../../services/notificationsService", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../services/notificationsService")>()),
  fetchNotificationSummary: vi.fn(),
}));
vi.mock("../../services/adminService", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../services/adminService")>()),
  fetchAdminUnreadNotificationsCount: vi.fn().mockResolvedValue({ unread_count: 0 }),
}));

import { getCurrentUser } from "../../services/settingsService";
import { switchRole } from "../../services/authService";
import { fetchNotificationSummary } from "../../services/notificationsService";
import { resetNotifications } from "../../hooks/useNotifications";
import type { NotificationSummary } from "../../types/notification";

function summary(overrides: Partial<NotificationSummary> = {}): NotificationSummary {
  return {
    new_applications_count: 0,
    upcoming_interviews_count: 0,
    unread_count: 0,
    has_more: false,
    notifications: [],
    ...overrides,
  };
}

beforeEach(() => {
  resetNotifications();
  vi.mocked(fetchNotificationSummary).mockReset();
  vi.mocked(fetchNotificationSummary).mockResolvedValue(summary());
});

function signedInAs(sessionRole: SessionRole, accountRoles: SessionRole[]) {
  saveTokens(fakeJwt({ role: sessionRole }), "refresh");
  vi.mocked(getCurrentUser).mockResolvedValue({
    id: 1,
    email: "admin@example.com",
    full_name: "Admin",
    is_superuser: accountRoles.includes("admin"),
    available_roles: accountRoles,
    active_role: sessionRole,
  } as UserProfile);
}

function renderSidebar() {
  renderWithProviders(
    <Sidebar open={false} collapsed={false} onClose={vi.fn()} onToggleCollapse={vi.fn()} />,
    { path: "/dashboard" },
  );
}

describe("Sidebar admin group", () => {
  beforeEach(() => {
    invalidateCurrentUser();
    vi.mocked(getCurrentUser).mockReset();
    vi.mocked(switchRole).mockReset();
  });

  it("is hidden from a regular HR account", async () => {
    signedInAs("user", ["user"]);
    renderSidebar();
    await screen.findByText("Dashboard");
    await waitFor(() => expect(getCurrentUser).toHaveBeenCalled());
    expect(screen.queryByText("Admin")).toBeNull();
    expect(screen.queryByText("HR Users")).toBeNull();
  });

  it("offers HR Users as plain links in an admin session", async () => {
    signedInAs("admin", ["user", "admin"]);
    renderSidebar();
    const users = await screen.findByRole("link", { name: "HR Users" });
    expect(users.getAttribute("href")).toBe("/admin/users");
  });

  it("asks the server to switch workspace from an HR session, then opens HR Users", async () => {
    signedInAs("user", ["user", "admin"]);
    vi.mocked(switchRole).mockResolvedValueOnce({
      access_token: fakeJwt({ role: "admin" }),
      refresh_token: "r",
      token_type: "bearer",
    } as never);
    renderSidebar();
    fireEvent.click(await screen.findByRole("button", { name: "HR Users" }));
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/admin/users"));
    expect(switchRole).toHaveBeenCalledWith("admin");
  });
});

describe("Sidebar notification badges", () => {
  beforeEach(() => {
    invalidateCurrentUser();
    vi.mocked(getCurrentUser).mockReset();
    signedInAs("user", ["user"]);
  });

  function badgeOf(name: string): string | null {
    const link = screen.getByRole("link", { name: new RegExp(`^${name}`) });
    return link.querySelector(".sidebar-link-badge")?.textContent ?? null;
  }

  it("shows new applications and the next 24 hours' interviews", async () => {
    vi.mocked(fetchNotificationSummary).mockResolvedValue(
      summary({ new_applications_count: 5, upcoming_interviews_count: 2, unread_count: 7 }),
    );
    renderSidebar();
    await waitFor(() => expect(badgeOf("Applications")).toBe("5"));
    expect(badgeOf("Interviews")).toBe("2");
    expect(badgeOf("Candidates")).toBeNull();
    expect(badgeOf("Jobs")).toBeNull();
  });

  it("hides a badge at zero and caps a large one", async () => {
    vi.mocked(fetchNotificationSummary).mockResolvedValue(
      summary({ new_applications_count: 0, upcoming_interviews_count: 150 }),
    );
    renderSidebar();
    await waitFor(() => expect(badgeOf("Interviews")).toBe("99+"));
    expect(badgeOf("Applications")).toBeNull();
  });

  it("shows no badges when the summary cannot be loaded", async () => {
    vi.mocked(fetchNotificationSummary).mockRejectedValue(new Error("offline"));
    renderSidebar();
    await screen.findByRole("link", { name: /^Applications/ });
    await waitFor(() => expect(fetchNotificationSummary).toHaveBeenCalled());
    expect(badgeOf("Applications")).toBeNull();
    expect(badgeOf("Interviews")).toBeNull();
  });

  it("does not poll the HR summary in the admin console", async () => {
    signedInAs("admin", ["user", "admin"]);
    renderWithProviders(
      <Sidebar open={false} collapsed={false} onClose={vi.fn()} onToggleCollapse={vi.fn()} variant="admin" />,
      { path: "/admin/dashboard" },
    );
    await screen.findByRole("link", { name: /HR Users/ });
    expect(fetchNotificationSummary).not.toHaveBeenCalled();
  });
});

describe("Sidebar Team (coming soon)", () => {
  beforeEach(() => {
    invalidateCurrentUser();
    vi.mocked(getCurrentUser).mockReset();
    signedInAs("user", ["user"]);
  });

  it("lists Team with a Soon tag and opens /team", async () => {
    renderSidebar();
    const team = await screen.findByRole("link", { name: /^Team/ });
    expect(team.getAttribute("href")).toBe("/team");
    expect(team.querySelector(".sidebar-link-badge--soon")?.textContent).toBe("Soon");
    fireEvent.click(team);
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/team"));
  });
});
