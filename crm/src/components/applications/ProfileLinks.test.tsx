import { describe, expect, it } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import ProfileLinks from "./ProfileLinks";
import ApplicationAnswers from "./ApplicationAnswers";
import { LanguageProvider } from "../../contexts/LanguageContext";
import type { ApplicantAnswer } from "../../types/candidate";

function renderWithLang(ui: React.ReactNode, lang: string = "en") {
  localStorage.setItem("resume-analyzer-language", lang);
  return render(<LanguageProvider>{ui}</LanguageProvider>);
}

function answer(key: string, value: unknown, type = "url"): ApplicantAnswer {
  return { field_id: key, key, label: key, type, value };
}

describe("ProfileLinks", () => {
  it("shows the candidate's links as new-tab buttons marked unverified", async () => {
    renderWithLang(
      <ProfileLinks
        answers={[
          answer("full_name", "Jane Doe", "text"),
          answer("github_url", "https://github.com/janedoe"),
          answer("linkedin_url", "https://www.linkedin.com/in/jane-doe"),
          answer("portfolio_url", "https://jane.dev/work"),
        ]}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText("The candidate entered these links; they are not verified.")).toBeTruthy();
    });
    const links = screen.getAllByRole("link");
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "https://github.com/janedoe",
      "https://www.linkedin.com/in/jane-doe",
      "https://jane.dev/work",
    ]);
    for (const link of links) {
      expect(link.getAttribute("target")).toBe("_blank");
      expect(link.getAttribute("rel")).toContain("noopener");
      expect(link.getAttribute("rel")).toContain("noreferrer");
    }
    expect(screen.getByRole("link", { name: "GitHub (opens in a new tab)" })).toBeTruthy();
    expect(screen.getByText("jane.dev")).toBeTruthy();
  });

  it("is translated", async () => {
    renderWithLang(<ProfileLinks answers={[answer("portfolio_url", "https://jane.dev")]} />, "uz");
    await waitFor(() => {
      expect(screen.getByText("Bu havolalarni nomzod kiritgan, ular tekshirilmagan.")).toBeTruthy();
    });
  });

  it("renders nothing without safe links", () => {
    const { container } = renderWithLang(
      <ProfileLinks
        answers={[
          answer("github_url", "https://github.com.evil.com/janedoe"),
          answer("portfolio_url", "javascript:alert(1)"),
        ]}
      />,
    );
    expect(container.querySelector(".profile-links")).toBeNull();
  });

  it("renders nothing without answers", () => {
    const { container } = renderWithLang(<ProfileLinks answers={undefined} />);
    expect(container.querySelector(".profile-links")).toBeNull();
  });
});

describe("ApplicationAnswers links", () => {
  it("makes web links clickable and labels the profile questions", async () => {
    renderWithLang(
      <ApplicationAnswers
        answers={[
          answer("github_url", "https://github.com/janedoe"),
          answer("portfolio_url", "https://jane.dev/work"),
          answer("custom_link", "javascript:alert(1)"),
        ]}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText("GitHub profile")).toBeTruthy();
    });
    expect(screen.getByText("Portfolio link")).toBeTruthy();
    const github = screen.getByRole("link", { name: "https://github.com/janedoe" });
    expect(github.getAttribute("rel")).toContain("noopener");
    expect(screen.getByRole("link", { name: "https://jane.dev/work" })).toBeTruthy();
    // A non-web "link" stays plain text.
    expect(screen.getByText("javascript:alert(1)").closest("a")).toBeNull();
  });
});
