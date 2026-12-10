import { describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import AuthRoleSwitch, { type AuthAudience, type AuthRoleSwitchMode } from "./AuthRoleSwitch";
import { LanguageProvider } from "../../contexts/LanguageContext";
import { LocationProbe } from "../../test/utils";

function renderSwitch(active: AuthAudience, mode: AuthRoleSwitchMode, next?: string | null) {
  render(
    <LanguageProvider>
      <MemoryRouter initialEntries={["/start"]}>
        <Routes>
          <Route path="*" element={<AuthRoleSwitch active={active} mode={mode} next={next} />} />
        </Routes>
        <LocationProbe />
      </MemoryRouter>
    </LanguageProvider>,
  );
}

const hrLink = () => screen.getByRole("link", { name: /continue as hr/i });
const candidateLink = () => screen.getByRole("link", { name: /continue as a candidate/i });

describe("AuthRoleSwitch", () => {
  it("links the HR and candidate sign-in pages and marks the current one", () => {
    renderSwitch("hr", "login");
    expect(screen.getByRole("navigation", { name: /choose how you continue/i })).toBeTruthy();
    expect(hrLink().getAttribute("href")).toBe("/login");
    expect(hrLink().getAttribute("aria-current")).toBe("page");
    expect(candidateLink().getAttribute("href")).toBe("/candidate/login");
    expect(candidateLink().hasAttribute("aria-current")).toBe(false);
  });

  it("keeps sign-up pages on sign-up", () => {
    renderSwitch("candidate", "register");
    expect(hrLink().getAttribute("href")).toBe("/register");
    expect(candidateLink().getAttribute("href")).toBe("/candidate/register");
    expect(candidateLink().getAttribute("aria-current")).toBe("page");
  });

  it("carries a safe candidate return path, never to the HR side", () => {
    renderSwitch("candidate", "login", "/apply/abc");
    expect(candidateLink().getAttribute("href")).toBe("/candidate/login?next=%2Fapply%2Fabc");
    expect(hrLink().getAttribute("href")).toBe("/login");
  });

  it.each(["https://evil.example", "//evil.example", "/\\evil.example"])(
    "drops an off-site return path (%s)",
    (next) => {
      renderSwitch("candidate", "login", next);
      expect(candidateLink().getAttribute("href")).toBe("/candidate/login");
    },
  );

  it("navigates when the other side is chosen", () => {
    renderSwitch("hr", "login");
    fireEvent.click(candidateLink());
    expect(screen.getByTestId("location").textContent).toBe("/candidate/login");
  });
});
