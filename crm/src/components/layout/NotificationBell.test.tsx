import { act } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import NotificationBell from "./NotificationBell";
import Toaster from "../ui/Toaster";
import { saveTokens } from "../../auth/tokenStorage";
import { refreshNotifications, resetNotifications } from "../../hooks/useNotifications";
import { fakeJwt, renderWithProviders } from "../../test/utils";
import type { Language } from "../../contexts/languages";
import type { NotificationItem, NotificationSummary } from "../../types/notification";

vi.mock("../../services/notificationsService", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../services/notificationsService")>()),
  fetchNotificationSummary: vi.fn(),
  fetchNotificationPage: vi.fn(),
  markNotificationRead: vi.fn(),
  markAllNotificationsRead: vi.fn(),
  deleteReadNotifications: vi.fn(),
}));

import {
  deleteReadNotifications,
  fetchNotificationPage,
  fetchNotificationSummary,
  markAllNotificationsRead,
  markNotificationRead,
} from "../../services/notificationsService";

const fetchSummary = vi.mocked(fetchNotificationSummary);
const fetchPage = vi.mocked(fetchNotificationPage);
const markRead = vi.mocked(markNotificationRead);
const markAll = vi.mocked(markAllNotificationsRead);
const clearRead = vi.mocked(deleteReadNotifications);

function minutesAgo(minutes: number): string {
  return new Date(Date.now() - minutes * 60_000).toISOString();
}

function hoursFromNow(hours: number): string {
  return new Date(Date.now() + hours * 3_600_000).toISOString();
}

function received(overrides: Partial<NotificationItem> = {}): NotificationItem {
  return {
    id: 30,
    type: "application_received",
    created_at: minutesAgo(5),
    is_read: false,
    is_own: false,
    actor_name: null,
    job_id: 4,
    application_id: 12,
    interview_id: null,
    data: { candidate_name: "Malika Rahimova", position: "Data Analyst", company: "Acme" },
    ...overrides,
  };
}

function upcoming(): NotificationItem {
  return received({
    id: 29,
    type: "interview_upcoming",
    created_at: minutesAgo(30),
    interview_id: 7,
    data: { candidate_name: "Malika Rahimova", scheduled_at: hoursFromNow(3) },
  });
}

function analysis(): NotificationItem {
  return received({
    id: 28,
    type: "ai_analysis_completed",
    created_at: minutesAgo(90),
    is_read: true,
    data: { candidate_name: "Malika Rahimova", position: "Data Analyst", score: 87 },
  });
}

function jobUpdatedByAdmin(): NotificationItem {
  return received({
    id: 27,
    type: "job_updated",
    created_at: new Date(Date.now() - 3 * 86_400_000).toISOString(),
    is_read: true,
    actor_name: "Administrator",
    application_id: null,
    data: { position: "Data Analyst", company: "Acme" },
  });
}

function summary(overrides: Partial<NotificationSummary> = {}): NotificationSummary {
  return {
    new_applications_count: 1,
    upcoming_interviews_count: 1,
    unread_count: 2,
    notifications: [received(), upcoming(), analysis(), jobUpdatedByAdmin()],
    has_more: false,
    ...overrides,
  };
}

function renderBell(language: Language = "en") {
  localStorage.setItem("resume-analyzer-language", language);
  return renderWithProviders(
    <>
      <NotificationBell />
      <Toaster />
    </>,
    { path: "/dashboard" },
  );
}

function bellButton() {
  return screen.findByRole("button", { name: /^Notifications/ });
}

function badge() {
  return screen.queryByTestId("notification-badge");
}

async function openPanel(name: RegExp | string = /^Notifications/) {
  fireEvent.click(await screen.findByRole("button", { name }));
  return screen.findByRole("dialog", { name: "Notifications" });
}

function rows(panel: HTMLElement) {
  return Array.from(panel.querySelectorAll<HTMLElement>(".notification-row"));
}

beforeEach(() => {
  resetNotifications();
  fetchSummary.mockReset();
  fetchPage.mockReset();
  markRead.mockReset();
  markAll.mockReset();
  clearRead.mockReset();
  saveTokens(fakeJwt({ role: "user" }), "refresh");
});

describe("NotificationBell badge", () => {
  it("shows the unread count with an accessible label", async () => {
    fetchSummary.mockResolvedValue(summary({ unread_count: 3 }));
    renderBell();
    const button = await screen.findByRole("button", { name: "Notifications: 3 unread" });
    expect(within(button).getByTestId("notification-badge").textContent).toBe("3");
    expect(button.querySelector("svg.lucide-bell")).not.toBeNull();
    expect(button.getAttribute("aria-haspopup")).toBe("dialog");
    expect(button.getAttribute("aria-expanded")).toBe("false");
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

  it("rings when the unread count grows, not on the first load", async () => {
    fetchSummary.mockResolvedValue(summary({ unread_count: 1 }));
    renderBell();
    const button = await screen.findByRole("button", { name: "Notifications: 1 unread" });
    expect(button.querySelector(".header-bell-icon--ring")).toBeNull();

    fetchSummary.mockResolvedValue(summary({ unread_count: 2 }));
    await act(() => refreshNotifications());
    await screen.findByRole("button", { name: "Notifications: 2 unread" });
    expect(button.querySelector(".header-bell-icon--ring")).not.toBeNull();
  });
});

describe("NotificationBell panel", () => {
  it("lists events grouped by day, each with its icon, text and actor", async () => {
    fetchSummary.mockResolvedValue(summary());
    renderBell();
    const panel = await openPanel("Notifications: 2 unread");

    expect(within(panel).getByText("Today")).not.toBeNull();
    expect(within(panel).getByText("Earlier")).not.toBeNull();
    expect(within(panel).getByText("2 new")).not.toBeNull();

    const [application, interview, ai, job] = rows(panel);
    expect(application!.getAttribute("data-type")).toBe("application_received");
    expect(application!.textContent).toContain("New application");
    expect(application!.textContent).toContain("Malika Rahimova applied for Data Analyst");
    expect(application!.textContent).toContain("5 min ago");
    expect(application!.querySelector("svg.lucide-user-plus")).not.toBeNull();
    expect(application!.className).toContain("notification-row--unread");
    expect(within(application!).getByText(", Unread")).not.toBeNull();

    expect(interview!.textContent).toContain("Interview soon");
    expect(interview!.textContent).toMatch(/Malika Rahimova · (Today|Tomorrow), \d\d:\d\d/);

    expect(ai!.textContent).toContain("AI analysis ready");
    expect(ai!.textContent).toContain("Malika Rahimova scored 87/100");
    expect(ai!.className).not.toContain("notification-row--unread");

    expect(job!.textContent).toContain("Vacancy updated");
    expect(job!.textContent).toContain("by Administrator");
  });

  it("opening the panel marks nothing read", async () => {
    fetchSummary.mockResolvedValue(summary());
    renderBell();
    await openPanel("Notifications: 2 unread");
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(markRead).not.toHaveBeenCalled();
    expect(markAll).not.toHaveBeenCalled();
    expect(badge()?.textContent).toBe("2");
  });

  it("opens an event's page and marks it read", async () => {
    fetchSummary.mockResolvedValue(summary());
    markRead.mockResolvedValue(summary({ unread_count: 1 }));
    renderBell();
    const panel = await openPanel("Notifications: 2 unread");
    fireEvent.click(within(rows(panel)[0]!).getByText("New application"));

    expect((await screen.findByTestId("location")).textContent).toBe("/applications/12");
    expect(markRead).toHaveBeenCalledWith(30);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("opens the interview for an interview event", async () => {
    fetchSummary.mockResolvedValue(summary());
    markRead.mockResolvedValue(summary());
    renderBell();
    const panel = await openPanel();
    fireEvent.click(within(rows(panel)[1]!).getByText("Interview soon"));
    expect((await screen.findByTestId("location")).textContent).toBe("/interviews/7");
  });

  it("marks one event read without leaving the page", async () => {
    fetchSummary.mockResolvedValue(summary());
    markRead.mockResolvedValue(
      summary({
        unread_count: 1,
        notifications: summary().notifications.map((n) => (n.id === 30 ? { ...n, is_read: true } : n)),
      }),
    );
    renderBell();
    const panel = await openPanel("Notifications: 2 unread");
    fireEvent.click(within(rows(panel)[0]!).getByRole("button", { name: "Mark as read" }));

    expect(markRead).toHaveBeenCalledWith(30);
    await screen.findByRole("button", { name: "Notifications: 1 unread" });
    expect(screen.queryByTestId("location")).toBeNull();
    expect(rows(panel)[0]!.className).not.toContain("notification-row--unread");
  });

  it("marks everything shown as read, bounded by the newest id", async () => {
    fetchSummary.mockResolvedValue(summary());
    markAll.mockResolvedValue(
      summary({ unread_count: 0, notifications: summary().notifications.map((n) => ({ ...n, is_read: true })) }),
    );
    renderBell();
    const panel = await openPanel("Notifications: 2 unread");
    fireEvent.click(within(panel).getByRole("button", { name: "Mark all as read" }));

    expect(markAll).toHaveBeenCalledWith(30);
    await waitFor(() => expect(badge()).toBeNull());
    expect(panel.querySelectorAll(".notification-row--unread")).toHaveLength(0);
    expect((within(panel).getByRole("button", { name: "Mark all as read" }) as HTMLButtonElement).disabled).toBe(
      true,
    );
  });

  it("clears read events and keeps unread ones", async () => {
    fetchSummary.mockResolvedValue(summary());
    const unreadOnly = summary().notifications.filter((n) => !n.is_read);
    clearRead.mockResolvedValue(summary({ notifications: unreadOnly }));
    renderBell();
    const panel = await openPanel("Notifications: 2 unread");
    expect(rows(panel).length).toBeGreaterThan(unreadOnly.length);
    fireEvent.click(within(panel).getByRole("button", { name: "Clear all" }));

    await waitFor(() => expect(clearRead).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(rows(panel)).toHaveLength(unreadOnly.length));
    expect(panel.querySelectorAll(".notification-row--unread")).toHaveLength(unreadOnly.length);
    expect((within(panel).getByRole("button", { name: "Clear all" }) as HTMLButtonElement).disabled).toBe(true);
    await screen.findByRole("button", { name: "Notifications: 2 unread" });
  });

  it("restores the real state when marking read fails", async () => {
    fetchSummary.mockResolvedValue(summary());
    markRead.mockRejectedValue(new Error("500"));
    renderBell();
    const panel = await openPanel("Notifications: 2 unread");
    fireEvent.click(within(rows(panel)[0]!).getByRole("button", { name: "Mark as read" }));
    await waitFor(() => expect(markRead).toHaveBeenCalled());
    // The failure reloads the server's truth: still two unread.
    await screen.findByRole("button", { name: "Notifications: 2 unread" });
  });

  it("filters to unread events", async () => {
    fetchSummary.mockResolvedValue(summary());
    renderBell();
    const panel = await openPanel();
    fireEvent.click(within(panel).getByRole("tab", { name: /Unread/ }));
    expect(rows(panel).map((row) => row.getAttribute("data-type"))).toEqual([
      "application_received",
      "interview_upcoming",
    ]);
  });

  it("says when everything is read on the unread tab", async () => {
    fetchSummary.mockResolvedValue(
      summary({ unread_count: 0, notifications: [analysis(), jobUpdatedByAdmin()] }),
    );
    renderBell();
    const panel = await openPanel("Notifications");
    fireEvent.click(within(panel).getByRole("tab", { name: "Unread" }));
    expect(within(panel).getByText("You're all caught up")).not.toBeNull();
  });

  it("loads older events", async () => {
    fetchSummary.mockResolvedValue(summary({ has_more: true }));
    fetchPage.mockResolvedValue({
      notifications: [received({ id: 5, type: "job_created", is_read: true, created_at: minutesAgo(10_000) })],
      has_more: false,
    });
    renderBell();
    const panel = await openPanel();
    fireEvent.click(within(panel).getByRole("button", { name: "Show older" }));

    expect(fetchPage).toHaveBeenCalledWith(27);
    await waitFor(() => expect(rows(panel)).toHaveLength(5));
    expect(rows(panel)[4]!.textContent).toContain("Vacancy created");
    expect(within(panel).queryByRole("button", { name: "Show older" })).toBeNull();
  });

  it("shows an empty state", async () => {
    fetchSummary.mockResolvedValue(summary({ unread_count: 0, notifications: [] }));
    renderBell();
    const panel = await openPanel("Notifications");
    expect(within(panel).getByText("No notifications yet")).not.toBeNull();
    expect(rows(panel)).toHaveLength(0);
  });

  it("says so when the list cannot be loaded, with a retry", async () => {
    fetchSummary.mockRejectedValue(new Error("offline"));
    renderBell();
    const panel = await openPanel();
    expect(await within(panel).findByRole("alert")).not.toBeNull();

    fetchSummary.mockResolvedValue(summary());
    fireEvent.click(within(panel).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(rows(panel)).toHaveLength(4));
  });

  it("closes with Escape and returns focus to the bell", async () => {
    fetchSummary.mockResolvedValue(summary());
    renderBell();
    const button = await bellButton();
    fireEvent.click(button);
    const panel = await screen.findByRole("dialog");
    expect(button.getAttribute("aria-expanded")).toBe("true");
    expect(document.activeElement).toBe(panel);

    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(button);
    expect(button.getAttribute("aria-expanded")).toBe("false");
  });

  it("closes on a click outside, but not on a click inside", async () => {
    fetchSummary.mockResolvedValue(summary());
    renderBell();
    const panel = await openPanel();
    fireEvent.mouseDown(panel);
    expect(screen.queryByRole("dialog")).not.toBeNull();
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("renders a hostile name as plain text", async () => {
    const name = '<img src=x onerror="alert(1)">';
    fetchSummary.mockResolvedValue(
      summary({ notifications: [received({ data: { candidate_name: name, position: "QA" } })] }),
    );
    renderBell();
    const panel = await openPanel();
    expect(rows(panel)[0]!.textContent).toContain(name);
    expect(document.querySelector('img[src="x"]')).toBeNull();
  });
});

describe("NotificationBell pop-ups", () => {
  it("pops up events that arrive later, with a View button", async () => {
    fetchSummary.mockResolvedValueOnce(summary({ unread_count: 0, notifications: [analysis()] }));
    renderBell();
    await screen.findByRole("button", { name: "Notifications" });
    await waitFor(() => expect(fetchSummary).toHaveBeenCalledTimes(1));
    await act(async () => {
      await Promise.resolve();
    });

    const fresh = received({ id: 40, data: { candidate_name: "Aziz", position: "Backend Developer" } });
    fetchSummary.mockResolvedValue(summary({ unread_count: 1, notifications: [fresh, analysis()] }));
    markRead.mockResolvedValue(summary({ unread_count: 0 }));
    await act(() => refreshNotifications());

    const toast = await screen.findByText("Aziz applied for Backend Developer");
    fireEvent.click(within(toast.closest(".toast") as HTMLElement).getByRole("button", { name: "View" }));
    expect((await screen.findByTestId("location")).textContent).toBe("/applications/12");
    expect(markRead).toHaveBeenCalledWith(40);
  });

  it("does not pop up the first load, the user's own actions or read events", async () => {
    fetchSummary.mockResolvedValueOnce(summary());
    renderBell();
    await screen.findByRole("button", { name: "Notifications: 2 unread" });
    await waitFor(() => expect(fetchSummary).toHaveBeenCalledTimes(1));
    await act(async () => {
      await Promise.resolve();
    });

    fetchSummary.mockResolvedValue(
      summary({
        unread_count: 3,
        notifications: [
          received({ id: 41, type: "job_created", is_own: true, data: { position: "Own vacancy" } }),
          received({ id: 40, is_read: true, data: { candidate_name: "Already read" } }),
          ...summary().notifications,
        ],
      }),
    );
    await act(() => refreshNotifications());
    await screen.findByRole("button", { name: "Notifications: 3 unread" });
    expect(document.querySelector(".toast")).toBeNull();
  });

  it("groups a burst of arrivals into one pop-up", async () => {
    fetchSummary.mockResolvedValueOnce(summary({ unread_count: 0, notifications: [] }));
    renderBell();
    await screen.findByRole("button", { name: "Notifications" });
    await waitFor(() => expect(fetchSummary).toHaveBeenCalledTimes(1));
    await act(async () => {
      await Promise.resolve();
    });

    const burst = [44, 43, 42, 41, 40].map((id) => received({ id }));
    fetchSummary.mockResolvedValue(summary({ unread_count: 5, notifications: burst }));
    await act(() => refreshNotifications());
    expect(await screen.findByText("5 new notifications")).not.toBeNull();
    expect(document.querySelectorAll(".toast")).toHaveLength(1);
  });
});

describe("NotificationBell translations and themes", () => {
  const cases: { language: Language; theme: "light" | "dark"; bell: string; title: string; markAll: string }[] = [
    {
      language: "uz",
      theme: "light",
      bell: "Bildirishnomalar: 2 ta o'qilmagan",
      title: "Yangi ariza",
      markAll: "Hammasini o'qildi qilish",
    },
    {
      language: "kiril",
      theme: "dark",
      bell: "Билдиришномалар: 2 та ўқилмаган",
      title: "Янги ариза",
      markAll: "Ҳаммасини ўқилди қилиш",
    },
    {
      language: "ru",
      theme: "dark",
      bell: "Уведомления: непрочитанных — 2",
      title: "Новая заявка",
      markAll: "Прочитать все",
    },
    {
      language: "en",
      theme: "light",
      bell: "Notifications: 2 unread",
      title: "New application",
      markAll: "Mark all as read",
    },
  ];

  it.each(cases)("is translated in $language ($theme theme)", async ({ language, theme, bell, title, markAll: label }) => {
    localStorage.setItem("resume-analyzer-theme", theme);
    fetchSummary.mockResolvedValue(summary());
    renderBell(language);

    fireEvent.click(await screen.findByRole("button", { name: bell }));
    expect(document.documentElement.getAttribute("data-theme")).toBe(theme);
    const panel = await screen.findByRole("dialog");
    await within(panel).findByText(title);
    expect(within(panel).getByRole("button", { name: label })).not.toBeNull();
    // No raw translation keys or placeholders anywhere in the panel.
    expect(panel.textContent).not.toMatch(/notificationCenter\.|statusMeta\./);
    expect(panel.textContent).not.toMatch(/\{(name|position|when|count|score|time|company|total)\}/);
  });
});
