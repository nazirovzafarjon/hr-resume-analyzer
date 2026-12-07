import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import NotificationBell from "./NotificationBell";
import { saveTokens } from "../../auth/tokenStorage";
import { resetNotifications } from "../../hooks/useNotifications";
import { fakeJwt, renderWithProviders } from "../../test/utils";
import type { Language } from "../../contexts/languages";
import type { NotificationItem, NotificationSummary } from "../../types/notification";

vi.mock("../../services/notificationsService", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../services/notificationsService")>()),
  fetchNotificationSummary: vi.fn(),
  markNotificationsSeen: vi.fn(),
}));

import { fetchNotificationSummary, markNotificationsSeen } from "../../services/notificationsService";

const fetchSummary = vi.mocked(fetchNotificationSummary);
const markSeen = vi.mocked(markNotificationsSeen);
const AS_OF = "2026-12-01T10:00:00Z";

function minutesAgo(minutes: number): string {
  return new Date(Date.now() - minutes * 60_000).toISOString();
}

function hoursFromNow(hours: number): string {
  return new Date(Date.now() + hours * 3_600_000).toISOString();
}

function newApplication(): NotificationItem {
  return {
    id: "new_application:12",
    type: "new_application",
    occurred_at: minutesAgo(5),
    is_read: false,
    application_id: 12,
    interview_id: null,
    candidate_name: "Malika Rahimova",
    position: "Data Analyst",
    scheduled_at: null,
    ai_score: null,
  };
}

function analysis(): NotificationItem {
  return {
    ...newApplication(),
    id: "ai_analysis_completed:3",
    type: "ai_analysis_completed",
    occurred_at: minutesAgo(90),
    is_read: true,
    ai_score: 87,
  };
}

function interview(): NotificationItem {
  return {
    ...newApplication(),
    id: "interview_upcoming:7:1764583200",
    type: "interview_upcoming",
    occurred_at: minutesAgo(30),
    interview_id: 7,
    scheduled_at: hoursFromNow(3),
  };
}

function summary(overrides: Partial<NotificationSummary> = {}): NotificationSummary {
  return {
    new_applications_count: 1,
    upcoming_interviews_count: 1,
    unread_count: 2,
    as_of: AS_OF,
    notifications: [newApplication(), interview(), analysis()],
    ...overrides,
  };
}

function renderBell(language: Language = "en") {
  localStorage.setItem("resume-analyzer-language", language);
  return renderWithProviders(<NotificationBell />, { path: "/dashboard" });
}

function bellButton() {
  return screen.findByRole("button", { name: /^Notifications/ });
}

function badge() {
  return screen.queryByTestId("notification-badge");
}

beforeEach(() => {
  resetNotifications();
  fetchSummary.mockReset();
  markSeen.mockReset();
  saveTokens(fakeJwt({ role: "user" }), "refresh");
});

describe("NotificationBell badge", () => {
  it("shows the unread count with an accessible label", async () => {
    fetchSummary.mockResolvedValue(summary({ unread_count: 3 }));
    renderBell();
    const button = await screen.findByRole("button", { name: "Notifications: 3 unread" });
    expect(within(button).getByTestId("notification-badge").textContent).toBe("3");
    expect(button.querySelector("svg.lucide-bell")).not.toBeNull();
    expect(button.getAttribute("aria-haspopup")).toBe("menu");
  });

  it("hides the badge when nothing is unread", async () => {
    fetchSummary.mockResolvedValue(summary({ unread_count: 0 }));
    renderBell();
    await screen.findByRole("button", { name: "Notifications" });
    await waitFor(() => expect(fetchSummary).toHaveBeenCalled());
    expect(badge()).toBeNull();
  });

  it("caps a large count at 99+", async () => {
    fetchSummary.mockResolvedValue(summary({ unread_count: 250 }));
    renderBell();
    await screen.findByRole("button", { name: "Notifications: 250 unread" });
    expect(badge()?.textContent).toBe("99+");
  });

  it("shows no badge while the count is unknown", async () => {
    fetchSummary.mockRejectedValue(new Error("offline"));
    renderBell();
    await bellButton();
    await waitFor(() => expect(fetchSummary).toHaveBeenCalled());
    expect(badge()).toBeNull();
  });
});

describe("NotificationBell panel", () => {
  it("lists each event type with its own icon and text", async () => {
    fetchSummary.mockResolvedValue(summary());
    markSeen.mockResolvedValue(summary({ unread_count: 0 }));
    renderBell();
    fireEvent.click(await screen.findByRole("button", { name: "Notifications: 2 unread" }));

    const menu = await screen.findByRole("menu");
    const items = await within(menu).findAllByRole("menuitem");
    expect(items).toHaveLength(3);
    const [application, interview, analysis] = items;

    expect(application!.getAttribute("data-type")).toBe("new_application");
    expect(application!.textContent).toContain("New application");
    expect(application!.textContent).toContain("Malika Rahimova applied for Data Analyst");
    expect(application!.textContent).toContain("5 min ago");
    expect(application!.querySelector("svg.lucide-file-text")).not.toBeNull();

    expect(interview!.textContent).toContain("Interview soon");
    expect(interview!.textContent).toMatch(/Malika Rahimova · (Today|Tomorrow), \d\d:\d\d/);
    expect(interview!.querySelector("svg.lucide-calendar-clock")).not.toBeNull();

    expect(analysis!.textContent).toContain("AI analysis ready");
    expect(analysis!.textContent).toContain("Score 87/100");
    expect(analysis!.textContent).toContain("1 h ago");
    expect(analysis!.querySelector("svg.lucide-sparkles")).not.toBeNull();
  });

  it("highlights unread events, and keeps them highlighted while open", async () => {
    fetchSummary.mockResolvedValue(summary());
    markSeen.mockResolvedValue(
      summary({
        unread_count: 0,
        notifications: [newApplication(), interview(), analysis()].map((n) => ({ ...n, is_read: true })),
      }),
    );
    renderBell();
    fireEvent.click(await screen.findByRole("button", { name: "Notifications: 2 unread" }));

    await waitFor(() => expect(markSeen).toHaveBeenCalledWith(AS_OF));
    await screen.findByRole("button", { name: "Notifications" });
    const unread = document.querySelectorAll(".notification-item--unread");
    expect(Array.from(unread, (el) => el.getAttribute("data-type"))).toEqual([
      "new_application",
      "interview_upcoming",
    ]);
    expect(within(unread[0] as HTMLElement).getByText("Unread")).not.toBeNull();
  });

  it("marks the shown events as read and clears the badge", async () => {
    fetchSummary.mockResolvedValue(summary({ unread_count: 4 }));
    markSeen.mockResolvedValue(summary({ unread_count: 0 }));
    renderBell();
    fireEvent.click(await screen.findByRole("button", { name: "Notifications: 4 unread" }));

    await waitFor(() => expect(markSeen).toHaveBeenCalledTimes(1));
    expect(markSeen).toHaveBeenCalledWith(AS_OF);
    await waitFor(() => expect(badge()).toBeNull());
  });

  it("keeps the unread count when marking as read fails", async () => {
    fetchSummary.mockResolvedValue(summary({ unread_count: 4 }));
    markSeen.mockRejectedValue(new Error("500"));
    renderBell();
    fireEvent.click(await screen.findByRole("button", { name: "Notifications: 4 unread" }));

    await waitFor(() => expect(markSeen).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(badge()?.textContent).toBe("4");
  });

  it("opens the event's page", async () => {
    fetchSummary.mockResolvedValue(summary());
    markSeen.mockResolvedValue(summary({ unread_count: 0 }));
    renderBell();
    fireEvent.click(await bellButton());
    const items = await within(await screen.findByRole("menu")).findAllByRole("menuitem");
    fireEvent.click(items[0]!);
    expect((await screen.findByTestId("location")).textContent).toBe("/applications/12");
  });

  it("opens the interview for an upcoming interview", async () => {
    fetchSummary.mockResolvedValue(summary());
    markSeen.mockResolvedValue(summary({ unread_count: 0 }));
    renderBell();
    fireEvent.click(await bellButton());
    const items = await within(await screen.findByRole("menu")).findAllByRole("menuitem");
    fireEvent.click(items[1]!);
    expect((await screen.findByTestId("location")).textContent).toBe("/interviews/7");
  });

  it("shows an empty state", async () => {
    fetchSummary.mockResolvedValue(summary({ unread_count: 0, notifications: [] }));
    markSeen.mockResolvedValue(summary({ unread_count: 0, notifications: [] }));
    renderBell();
    fireEvent.click(await screen.findByRole("button", { name: "Notifications" }));
    const menu = await screen.findByRole("menu");
    expect(await within(menu).findByText("No notifications yet")).not.toBeNull();
    expect(within(menu).queryAllByRole("menuitem")).toHaveLength(0);
  });

  it("says so when the list cannot be loaded", async () => {
    fetchSummary.mockRejectedValue(new Error("offline"));
    renderBell();
    fireEvent.click(await bellButton());
    expect(await screen.findByRole("alert")).not.toBeNull();
    expect(markSeen).not.toHaveBeenCalled();
  });

  it("closes with Escape and returns focus to the bell", async () => {
    fetchSummary.mockResolvedValue(summary());
    markSeen.mockResolvedValue(summary({ unread_count: 0 }));
    renderBell();
    const button = await bellButton();
    fireEvent.click(button);
    await screen.findByRole("menu");

    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(button);
    expect(button.getAttribute("aria-expanded")).toBe("false");
  });

  it("closes on a click outside, but not when its own list scrolls", async () => {
    fetchSummary.mockResolvedValue(summary());
    markSeen.mockResolvedValue(summary({ unread_count: 0 }));
    renderBell();
    fireEvent.click(await bellButton());
    const menu = await screen.findByRole("menu");

    fireEvent.scroll(menu);
    expect(screen.queryByRole("menu")).not.toBeNull();

    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("renders a hostile name as plain text", async () => {
    const name = '<img src=x onerror="alert(1)">';
    fetchSummary.mockResolvedValue(
      summary({ notifications: [{ ...newApplication(), candidate_name: name }] }),
    );
    markSeen.mockResolvedValue(summary({ unread_count: 0, notifications: [] }));
    renderBell();
    fireEvent.click(await bellButton());
    const item = await screen.findByRole("menuitem");
    expect(item.textContent).toContain(name);
    expect(document.querySelector('img[src="x"]')).toBeNull();
  });
});

describe("NotificationBell translations and themes", () => {
  const cases: { language: Language; theme: "light" | "dark"; bell: string; title: string }[] = [
    { language: "uz", theme: "light", bell: "Bildirishnomalar: 2 ta o'qilmagan", title: "Yangi ariza" },
    { language: "kiril", theme: "dark", bell: "Билдиришномалар: 2 та ўқилмаган", title: "Янги ариза" },
    { language: "ru", theme: "dark", bell: "Уведомления: непрочитанных — 2", title: "Новая заявка" },
    { language: "en", theme: "light", bell: "Notifications: 2 unread", title: "New application" },
  ];

  it.each(cases)("is translated in $language ($theme theme)", async ({ language, theme, bell, title }) => {
    localStorage.setItem("resume-analyzer-theme", theme);
    fetchSummary.mockResolvedValue(summary());
    markSeen.mockResolvedValue(summary({ unread_count: 0 }));
    renderBell(language);

    fireEvent.click(await screen.findByRole("button", { name: bell }));
    expect(document.documentElement.getAttribute("data-theme")).toBe(theme);
    const menu = await screen.findByRole("menu");
    await within(menu).findByText(title);
    // No raw translation keys anywhere in the panel.
    expect(menu.textContent).not.toMatch(/notificationCenter\./);
    expect(menu.textContent).not.toMatch(/\{(name|position|when|count|score|time)\}/);
  });
});
