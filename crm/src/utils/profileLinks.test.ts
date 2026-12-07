import { describe, expect, it } from "vitest";
import {
  normaliseGithubUrl,
  normaliseLinkedinUrl,
  profileLinksFromAnswers,
  safeWebLink,
} from "./profileLinks";
import { validateApplicationValues } from "./applicationFields";
import type { ApplicationFieldDef } from "../types/applicationForm";
import type { ApplicantAnswer } from "../types/candidate";

// Same cases as the backend's tests/test_profile_links.py, so both sides agree.
describe("normaliseGithubUrl", () => {
  it.each([
    ["https://github.com/octocat", "https://github.com/octocat"],
    ["http://github.com/octocat/", "https://github.com/octocat"],
    ["github.com/octocat", "https://github.com/octocat"],
    ["  https://www.github.com/octocat  ", "https://github.com/octocat"],
    ["HTTPS://GitHub.com/Octo-Cat", "https://github.com/Octo-Cat"],
    ["https://github.com/octocat/Hello-World", "https://github.com/octocat/Hello-World"],
    ["https://github.com/octocat/.github", "https://github.com/octocat/.github"],
    ["https://github.com/octocat?tab=repositories#top", "https://github.com/octocat"],
  ])("rebuilds %s", (typed, expected) => {
    expect(normaliseGithubUrl(typed)).toBe(expected);
  });

  it.each([
    "",
    "octocat",
    "https://gitlab.com/octocat",
    "https://github.com",
    "https://github.com/",
    "https://github.com.evil.com/octocat",
    "https://evil.com/github.com/octocat",
    "https://github.com@evil.com/octocat",
    "https://evil.com@github.com/octocat",
    "https://user:pass@github.com/octocat",
    "https://evil.com\\@github.com/octocat",
    "https://github.com:8443/octocat",
    "https://github.com./octocat",
    "https://gіthub.com/octocat",
    "javascript:alert(1)//github.com/octocat",
    "ftp://github.com/octocat",
    "https://github.com/-octocat",
    "https://github.com/octocat/repo/tree/main",
    "https://github.com/octocat/..",
    "https://github.com/x/../octocat",
    "https://github.com/octo cat",
    'https://github.com/octocat"onmouseover="x',
    `https://github.com/${"a".repeat(600)}`,
  ])("refuses %s", (typed) => {
    expect(normaliseGithubUrl(typed)).toBeNull();
  });
});

describe("normaliseLinkedinUrl", () => {
  it.each([
    ["https://www.linkedin.com/in/jane-doe", "https://www.linkedin.com/in/jane-doe"],
    ["linkedin.com/in/jane-doe/", "https://www.linkedin.com/in/jane-doe"],
    ["https://uz.linkedin.com/in/jane-doe", "https://www.linkedin.com/in/jane-doe"],
    [
      "https://www.linkedin.com/in/jane-doe-123?utm_source=share&utm_medium=member",
      "https://www.linkedin.com/in/jane-doe-123",
    ],
    [
      "https://www.linkedin.com/in/%D0%B7%D0%B0%D1%84%D0%B0%D1%80",
      "https://www.linkedin.com/in/%D0%B7%D0%B0%D1%84%D0%B0%D1%80",
    ],
  ])("rebuilds %s", (typed, expected) => {
    expect(normaliseLinkedinUrl(typed)).toBe(expected);
  });

  it("accepts a profile name in another alphabet", () => {
    expect(normaliseLinkedinUrl("https://www.linkedin.com/in/зафар-назиров")).toMatch(
      /^https:\/\/www\.linkedin\.com\/in\/%D0%B7/,
    );
  });

  it.each([
    "jane-doe",
    "https://www.linkedin.com/company/yollab",
    "https://www.linkedin.com/in/",
    "https://www.linkedin.com/in/ab",
    "https://lnkd.in/abcdef",
    "https://linkedin.com.evil.com/in/jane-doe",
    "https://www.linkedin.com@evil.com/in/jane-doe",
    "https://evil.linkedin.com.example/in/jane-doe",
    "https://abc.linkedin.com/in/jane-doe",
    "https://www.linkedin.com/in/jane.doe",
    "https://www.linkedin.com/in/jane-doe/details/skills",
    "data:text/html,<script>alert(1)</script>",
  ])("refuses %s", (typed) => {
    expect(normaliseLinkedinUrl(typed)).toBeNull();
  });
});

describe("safeWebLink", () => {
  it("keeps plain web links", () => {
    expect(safeWebLink(" https://jane.dev/work ")).toBe("https://jane.dev/work");
    expect(safeWebLink("http://example.com")).toBe("http://example.com/");
  });

  it.each([
    "javascript:alert(1)",
    "JaVaScRiPt:alert(1)",
    "data:text/html,hi",
    "//evil.com",
    "jane.dev",
    "https://user:pass@jane.dev",
    "https://jane.dev/<script>",
  ])("refuses %s", (typed) => {
    expect(safeWebLink(typed)).toBeNull();
  });
});

function answer(key: string, value: unknown, type = "url"): ApplicantAnswer {
  return { field_id: key, key, label: key, type, value };
}

describe("profileLinksFromAnswers", () => {
  it("returns GitHub, LinkedIn and portfolio in a fixed order", () => {
    const links = profileLinksFromAnswers([
      answer("portfolio_url", "https://www.jane.dev/work"),
      answer("full_name", "Jane", "text"),
      answer("linkedin_url", "https://www.linkedin.com/in/jane-doe"),
      answer("github_url", "https://github.com/janedoe"),
    ]);
    expect(links).toEqual([
      { kind: "github", href: "https://github.com/janedoe", host: "github.com" },
      { kind: "linkedin", href: "https://www.linkedin.com/in/jane-doe", host: "linkedin.com" },
      { kind: "portfolio", href: "https://www.jane.dev/work", host: "jane.dev" },
    ]);
  });

  it("drops anything that is not a safe link to the right site", () => {
    expect(
      profileLinksFromAnswers([
        answer("github_url", "https://github.com.evil.com/janedoe"),
        answer("linkedin_url", "javascript:alert(1)"),
        answer("portfolio_url", "javascript:alert(1)"),
        answer("github_url", ""),
        answer("linkedin_url", null),
      ]),
    ).toEqual([]);
  });

  it("reads the old combined question as LinkedIn or as the portfolio", () => {
    expect(
      profileLinksFromAnswers([answer("portfolio_or_linkedin_url", "linkedin.com/in/jane-doe")]),
    ).toEqual([
      { kind: "linkedin", href: "https://www.linkedin.com/in/jane-doe", host: "linkedin.com" },
    ]);
    expect(
      profileLinksFromAnswers([answer("portfolio_or_linkedin_url", "https://behance.net/jane")]),
    ).toEqual([{ kind: "portfolio", href: "https://behance.net/jane", host: "behance.net" }]);
  });

  it("keeps the first link of each kind", () => {
    const links = profileLinksFromAnswers([
      answer("linkedin_url", "https://www.linkedin.com/in/first-one"),
      answer("portfolio_or_linkedin_url", "https://www.linkedin.com/in/second-one"),
    ]);
    expect(links.map((link) => link.href)).toEqual(["https://www.linkedin.com/in/first-one"]);
  });
});

describe("validateApplicationValues for profile links", () => {
  const t = (key: string) => key;
  const fields: ApplicationFieldDef[] = [
    { id: "gh", key: "github_url", label: "GitHub", type: "url", required: false, description: "", options: [], order: 0 },
    { id: "li", key: "linkedin_url", label: "LinkedIn", type: "url", required: false, description: "", options: [], order: 1 },
    { id: "pf", key: "portfolio_url", label: "Portfolio", type: "url", required: false, description: "", options: [], order: 2 },
  ];

  it("accepts profile links typed without https://", () => {
    expect(
      validateApplicationValues(
        fields,
        { gh: "github.com/janedoe", li: "linkedin.com/in/jane-doe", pf: "https://jane.dev" },
        {},
        t,
      ),
    ).toEqual({});
  });

  it("names what a GitHub or LinkedIn answer should look like", () => {
    expect(
      validateApplicationValues(
        fields,
        { gh: "https://gitlab.com/janedoe", li: "https://www.linkedin.com/company/x", pf: "jane.dev" },
        {},
        t,
      ),
    ).toEqual({
      gh: "apply.errors.githubUrl",
      li: "apply.errors.linkedinUrl",
      pf: "apply.errors.url",
    });
  });
});
