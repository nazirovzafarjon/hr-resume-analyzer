import { describe, expect, it } from "vitest";
import { screen } from "@testing-library/react";
import TeamPage from "./TeamPage";
import { renderWithProviders } from "../../test/utils";

describe("TeamPage", () => {
  it("says the team workspace is coming soon and lists what it will bring", async () => {
    renderWithProviders(<TeamPage />, { path: "/team" });

    expect(await screen.findByRole("heading", { name: "Coming soon" })).toBeTruthy();
    expect(screen.getByText(/invite colleagues and hire together/i)).toBeTruthy();
    const planned = screen.getByRole("list", { name: "What is coming" });
    expect(planned.querySelectorAll("li")).toHaveLength(3);
    expect(screen.getByRole("link", { name: "Back to dashboard" }).getAttribute("href")).toBe("/dashboard");
  });
});
