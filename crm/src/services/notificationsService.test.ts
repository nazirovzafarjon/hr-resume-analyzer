import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./apiClient", () => ({ apiRequest: vi.fn() }));

import { apiRequest } from "./apiClient";
import {
  deleteReadNotifications,
  fetchNotificationPage,
  fetchNotificationSummary,
  formatBadgeCount,
  markAllNotificationsRead,
  markNotificationRead,
  notificationTarget,
  notificationTone,
  parseNotificationPage,
  parseNotificationSummary,
} from "./notificationsService";
import { NOTIFICATION_TYPES, type NotificationItem } from "../types/notification";

const request = vi.mocked(apiRequest);

function rawItem(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    id: 12,
    type: "application_received",
    created_at: "2026-12-01T09:30:00Z",
    is_read: false,
    is_own: false,
    actor_name: null,
    job_id: 4,
    application_id: 12,
    interview_id: null,
    data: { candidate_name: "Malika", position: "Data Analyst" },
    ...overrides,
  };
}

function rawSummary(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    new_applications_count: 0,
    upcoming_interviews_count: 0,
    unread_count: 0,
    notifications: [],
    has_more: false,
    ...overrides,
  };
}

function item(overrides: Record<string, unknown> = {}): NotificationItem {
  return parseNotificationSummary(rawSummary({ notifications: [rawItem(overrides)] })).notifications[0]!;
}

beforeEach(() => {
  request.mockReset();
});

describe("parseNotificationSummary", () => {
  it("keeps a well-formed summary", () => {
    const summary = parseNotificationSummary(
      rawSummary({
        new_applications_count: 5,
        upcoming_interviews_count: 2,
        unread_count: 3,
        has_more: true,
        notifications: [rawItem({ actor_name: "Dilnoza", is_own: true })],
      }),
    );
    expect(summary).toEqual({
      new_applications_count: 5,
      upcoming_interviews_count: 2,
      unread_count: 3,
      has_more: true,
      notifications: [
        {
          id: 12,
          type: "application_received",
          created_at: "2026-12-01T09:30:00Z",
          is_read: false,
          is_own: true,
          actor_name: "Dilnoza",
          job_id: 4,
          application_id: 12,
          interview_id: null,
          data: { candidate_name: "Malika", position: "Data Analyst" },
        },
      ],
    });
  });

  it("drops events it cannot trust or does not know", () => {
    const summary = parseNotificationSummary(
      rawSummary({
        notifications: [
          rawItem({ id: 1, type: "password_reset_requested" }),
          rawItem({ id: -2 }),
          rawItem({ id: 2.5 }),
          rawItem({ id: "3" }),
          rawItem({ id: 4, created_at: "soon" }),
          "not an object",
          null,
          rawItem({ id: 9 }),
          rawItem({ id: 9 }), // duplicate id
        ],
      }),
    );
    expect(summary.notifications.map((n) => n.id)).toEqual([9]);
  });

  it("sorts newest first and clears untrusted links", () => {
    const summary = parseNotificationSummary(
      rawSummary({
        notifications: [
          rawItem({ id: 3, application_id: -1, job_id: 1.5, interview_id: "7" }),
          rawItem({ id: 8 }),
        ],
      }),
    );
    expect(summary.notifications.map((n) => n.id)).toEqual([8, 3]);
    expect(summary.notifications[1]).toMatchObject({ application_id: null, job_id: null, interview_id: null });
  });

  it("normalises counts, text and numbers in the snapshot", () => {
    const summary = parseNotificationSummary(
      rawSummary({
        new_applications_count: -4,
        upcoming_interviews_count: "7",
        unread_count: 2.9,
        notifications: [
          rawItem({
            type: "ai_analysis_completed",
            actor_name: "   ",
            data: {
              candidate_name: 42,
              position: "  " + "x".repeat(500),
              score: 140.4,
              total: -1,
              succeeded: Number.NaN,
              scheduled_at: "tomorrow",
              status: "",
              target_url: "https://evil.example",
            },
          }),
        ],
      }),
    );
    expect(summary.new_applications_count).toBe(0);
    expect(summary.upcoming_interviews_count).toBe(0);
    expect(summary.unread_count).toBe(2);
    const [event] = summary.notifications;
    expect(event?.actor_name).toBeNull();
    expect(event?.data).toEqual({ position: "x".repeat(200), score: 100 });
  });

  it("treats only true as true", () => {
    const event = item({ is_read: "yes", is_own: 1 });
    expect(event.is_read).toBe(false);
    expect(event.is_own).toBe(false);
  });

  it("rejects something that is not a summary", () => {
    expect(() => parseNotificationSummary(null)).toThrow();
    expect(() => parseNotificationSummary({ unread_count: 1 })).toThrow();
    expect(() => parseNotificationSummary([])).toThrow();
  });
});

describe("parseNotificationPage", () => {
  it("keeps a page and rejects anything else", () => {
    expect(parseNotificationPage({ notifications: [rawItem()], has_more: true })).toMatchObject({
      has_more: true,
      notifications: [{ id: 12 }],
    });
    expect(() => parseNotificationPage({ has_more: true })).toThrow();
  });
});

describe("requests", () => {
  it("asks for older events with numeric bounds only", async () => {
    request.mockResolvedValue({ notifications: [], has_more: false });
    await fetchNotificationPage(41, 20);
    expect(request).toHaveBeenCalledWith("/notifications?before_id=41&limit=20", {
      auth: true,
      background: true,
    });
  });

  it("marks one or all read", async () => {
    request.mockResolvedValue(rawSummary());
    await markNotificationRead(5);
    expect(request).toHaveBeenLastCalledWith("/notifications/5/read", {
      method: "POST",
      auth: true,
      background: true,
    });
    await markAllNotificationsRead(9);
    expect(request).toHaveBeenLastCalledWith("/notifications/read-all", {
      method: "POST",
      auth: true,
      background: true,
      body: { up_to_id: 9 },
    });
    await deleteReadNotifications();
    expect(request).toHaveBeenLastCalledWith("/notifications/read", {
      method: "DELETE",
      auth: true,
      background: true,
    });
  });

  it("never shows the global progress bar", async () => {
    request.mockResolvedValue(rawSummary());
    await fetchNotificationSummary();
    expect(request).toHaveBeenLastCalledWith("/notifications/summary", { auth: true, background: true });
  });

  it("never sends a bad id", async () => {
    await expect(markNotificationRead(0)).rejects.toThrow();
    await expect(markNotificationRead(Number.NaN)).rejects.toThrow();
    await expect(markAllNotificationsRead(-1)).rejects.toThrow();
    expect(request).not.toHaveBeenCalled();
  });
});

describe("notificationTarget", () => {
  it("opens the application for application and analysis events", () => {
    expect(notificationTarget(item())).toBe("/applications/12");
    expect(notificationTarget(item({ type: "ai_analysis_completed" }))).toBe("/applications/12");
    expect(notificationTarget(item({ type: "application_status_changed" }))).toBe("/applications/12");
  });

  it("opens the interview, or its application when the interview is gone", () => {
    expect(notificationTarget(item({ type: "interview_upcoming", interview_id: 7 }))).toBe("/interviews/7");
    expect(notificationTarget(item({ type: "interview_cancelled", interview_id: null }))).toBe("/applications/12");
    expect(notificationTarget(item({ type: "interview_deleted", application_id: null }))).toBe("/interviews");
  });

  it("opens the candidate, the vacancy or the right list", () => {
    expect(notificationTarget(item({ type: "candidate_converted" }))).toBe("/candidates/12");
    expect(notificationTarget(item({ type: "job_created" }))).toBe("/jobs/4");
    expect(notificationTarget(item({ type: "job_deleted" }))).toBe("/jobs");
    expect(notificationTarget(item({ type: "application_deleted" }))).toBe("/jobs/4");
    expect(notificationTarget(item({ type: "application_deleted", job_id: null }))).toBe("/applications");
    expect(notificationTarget(item({ type: "ai_batch_completed" }))).toBe("/applications");
    expect(notificationTarget(item({ type: "password_changed" }))).toBe("/settings");
  });

  it("returns null when there is nothing left to open", () => {
    expect(notificationTarget(item({ application_id: null }))).toBeNull();
    expect(notificationTarget(item({ type: "candidate_converted", application_id: null }))).toBeNull();
  });

  it("never takes a link from the response", () => {
    const hostile = item({ target_url: "https://evil.example", url: "javascript:alert(1)" });
    expect(hostile).not.toHaveProperty("target_url");
    expect(hostile).not.toHaveProperty("url");
    expect(notificationTarget(hostile)).toBe("/applications/12");
  });

  it("has a route or a deliberate null for every type", () => {
    for (const type of NOTIFICATION_TYPES) {
      const target = notificationTarget(item({ type, interview_id: 3 }));
      expect(target === null || /^\/[a-z]+(\/\d+)?$/.test(target)).toBe(true);
    }
  });
});

describe("notificationTone", () => {
  it("gives every type a tone", () => {
    for (const type of NOTIFICATION_TYPES) {
      expect(notificationTone(type)).toMatch(/^(info|success|warning|danger|ai|brand|neutral)$/);
    }
    expect(notificationTone("application_deleted")).toBe("danger");
    expect(notificationTone("ai_analysis_completed")).toBe("ai");
  });
});

describe("formatBadgeCount", () => {
  it.each([
    [undefined, null],
    [null, null],
    [0, null],
    [-3, null],
    [1, "1"],
    [99, "99"],
    [100, "99+"],
    [4821, "99+"],
  ])("%s -> %s", (value, expected) => {
    expect(formatBadgeCount(value)).toBe(expected);
  });
});
