import { describe, expect, it } from "vitest";
import {
  formatBadgeCount,
  notificationTarget,
  parseNotificationSummary,
} from "./notificationsService";
import type { NotificationItem } from "../types/notification";

const AS_OF = "2026-12-01T10:00:00Z";

function rawItem(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    id: "new_application:12",
    type: "new_application",
    occurred_at: "2026-12-01T09:30:00Z",
    is_read: false,
    application_id: 12,
    interview_id: null,
    candidate_name: "Malika",
    position: "Data Analyst",
    scheduled_at: null,
    ai_score: null,
    ...overrides,
  };
}

function item(overrides: Partial<NotificationItem> = {}): NotificationItem {
  return parseNotificationSummary({ as_of: AS_OF, notifications: [rawItem(overrides)] })
    .notifications[0]!;
}

describe("parseNotificationSummary", () => {
  it("keeps a well-formed summary", () => {
    const summary = parseNotificationSummary({
      new_applications_count: 5,
      upcoming_interviews_count: 2,
      unread_count: 3,
      as_of: AS_OF,
      notifications: [rawItem()],
    });
    expect(summary).toEqual({
      new_applications_count: 5,
      upcoming_interviews_count: 2,
      unread_count: 3,
      as_of: AS_OF,
      notifications: [rawItem()],
    });
  });

  it("drops events it cannot trust or does not know", () => {
    const summary = parseNotificationSummary({
      as_of: AS_OF,
      notifications: [
        rawItem({ type: "password_reset" }),
        rawItem({ id: "a", application_id: -1 }),
        rawItem({ id: "b", application_id: 1.5 }),
        rawItem({ id: "c", application_id: "12" }),
        rawItem({ id: "d", occurred_at: "soon" }),
        rawItem({ id: "e", type: "interview_upcoming", interview_id: null }),
        rawItem({ id: "" }),
        "not an object",
        rawItem({ id: "ok" }),
        rawItem({ id: "ok" }), // duplicate id
      ],
    });
    expect(summary.notifications.map((n) => n.id)).toEqual(["ok"]);
  });

  it("normalises counts, text and scores", () => {
    const summary = parseNotificationSummary({
      new_applications_count: -4,
      upcoming_interviews_count: "7",
      unread_count: 2.9,
      as_of: AS_OF,
      notifications: [
        rawItem({ type: "ai_analysis_completed", ai_score: 140, candidate_name: 42, position: null }),
      ],
    });
    expect(summary.new_applications_count).toBe(0);
    expect(summary.upcoming_interviews_count).toBe(0);
    expect(summary.unread_count).toBe(2);
    expect(summary.notifications[0]).toMatchObject({ ai_score: 100, candidate_name: "", position: "" });
  });

  it("rejects something that is not a summary", () => {
    expect(() => parseNotificationSummary(null)).toThrow();
    expect(() => parseNotificationSummary({ notifications: [] })).toThrow();
    expect(() => parseNotificationSummary([])).toThrow();
  });
});

describe("notificationTarget", () => {
  it("opens the application for new applications and finished analyses", () => {
    expect(notificationTarget(item())).toBe("/applications/12");
    expect(notificationTarget(item({ type: "ai_analysis_completed", id: "ai_analysis_completed:3" }))).toBe(
      "/applications/12",
    );
  });

  it("opens the interview for an upcoming interview", () => {
    const upcoming = item({
      id: "interview_upcoming:7:1",
      type: "interview_upcoming",
      interview_id: 7,
      scheduled_at: "2026-12-01T15:00:00Z",
    });
    expect(notificationTarget(upcoming)).toBe("/interviews/7");
  });

  it("never takes a link from the response", () => {
    const hostile = item({ target_url: "https://evil.example" } as Partial<NotificationItem>);
    expect(hostile).not.toHaveProperty("target_url");
    expect(notificationTarget(hostile)).toBe("/applications/12");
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
