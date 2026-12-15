import { describe, expect, it } from "vitest";
import { screen } from "@testing-library/react";
import CandidateUpdateNote from "./CandidateUpdateNote";
import type { CandidateUpdateInfo } from "../../types/candidate";
import { renderWithProviders } from "../../test/utils";

const BASE: CandidateUpdateInfo = { kind: "status_update", status: "scheduled", send_after: "2026-12-15T10:15:00Z" };

function renderNote(update: CandidateUpdateInfo | null) {
  return renderWithProviders(<CandidateUpdateNote update={update} />);
}

describe("CandidateUpdateNote", () => {
  it("shows nothing when there is no email", () => {
    renderNote(null);
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("says when a scheduled email leaves and that it can be undone", () => {
    renderNote(BASE);
    expect(screen.getByRole("status").textContent).toMatch(/will be emailed .*Dec 15, 2026.*undo/i);
  });

  it("says when the last email was sent", () => {
    renderNote({ ...BASE, status: "delivered", sent_at: "2026-12-15T10:16:00Z" });
    expect(screen.getByRole("status").textContent).toMatch(/was emailed .*Dec 15, 2026/i);
  });

  it.each(["failed", "skipped", "bounced", "opted_out"] as const)("says the candidate did not get it (%s)", (status) => {
    renderNote({ ...BASE, status });
    expect(screen.getByRole("status").textContent).toMatch(/did not get/i);
  });
});
