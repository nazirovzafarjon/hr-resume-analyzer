/**
 * Candidate profile links (GitHub, LinkedIn, portfolio).
 *
 * Mirrors the backend's `app/services/profile_links.py`: a profile link must
 * point at the real site, so the text is parsed, checked part by part and
 * rebuilt from the checked parts. The backend stores the rebuilt link; the
 * HR buttons check again before linking anything, because stored answers
 * also include ones submitted before this check existed.
 */

import type { ApplicantAnswer } from "../types/candidate";

export const GITHUB_KEY = "github_url";
export const LINKEDIN_KEY = "linkedin_url";
export const PORTFOLIO_KEY = "portfolio_url";
/** The starter set's old combined question ("Portfolio or LinkedIn URL"). */
export const LEGACY_PORTFOLIO_KEY = "portfolio_or_linkedin_url";

const MAX_LINK_LENGTH = 500;
// Whitespace, backslashes (browsers read "\" as "/", a host-confusion trick),
// quotes, angle brackets and control characters.
// eslint-disable-next-line no-control-regex
const FORBIDDEN_CHARS = /[\s\\<>"'`\u0000-\u001f\u007f]/;

const GITHUB_HOSTS = new Set(["github.com", "www.github.com"]);
const GITHUB_PATH = /^\/([A-Za-z0-9][A-Za-z0-9-]{0,38})(\/[A-Za-z0-9._-]{1,100})?\/?$/;
const LINKEDIN_HOST = /^(?:www\.|[a-z]{2}\.)?linkedin\.com$/;
// Like the backend's [\w%-]: letters, digits, "_", "%" and "-".
const LINKEDIN_PATH = /^\/in\/([\p{L}\p{N}_%-]{3,100})\/?$/u;

type ParsedLink = { host: string; path: string };

/** Host and path of a candidate's link (read as https without a scheme), or null. */
function parseLink(text: string): ParsedLink | null {
  let value = text.trim();
  if (!value || value.length > MAX_LINK_LENGTH || FORBIDDEN_CHARS.test(value)) return null;
  if (!value.includes("://")) value = `https://${value}`;
  // The WHATWG parser quietly "fixes" some of what the backend refuses, so
  // the raw text is checked first: no credentials, no port, no "." or ".."
  // path segments.
  const authority = /^[a-z][a-z0-9+.-]*:\/\/([^/?#]*)/i.exec(value)?.[1] ?? "";
  if (authority.includes("@") || authority.includes(":")) return null;
  if (/\/\.{1,2}(?:[/?#]|$)/.test(value)) return null;
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return null;
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") return null;
  // Unicode in the path comes back percent-encoded, which the LinkedIn
  // pattern allows (like the backend's).
  return { host: url.hostname.toLowerCase(), path: url.pathname };
}

/** Canonical `https://github.com/<owner>[/<repo>]` link, or null. */
export function normaliseGithubUrl(text: string): string | null {
  const parsed = parseLink(text);
  if (!parsed || !GITHUB_HOSTS.has(parsed.host)) return null;
  const match = GITHUB_PATH.exec(parsed.path);
  if (!match) return null;
  return `https://github.com/${match[1]}${match[2] ?? ""}`;
}

/** Canonical `https://www.linkedin.com/in/<name>` link, or null. */
export function normaliseLinkedinUrl(text: string): string | null {
  const parsed = parseLink(text);
  if (!parsed || !LINKEDIN_HOST.test(parsed.host)) return null;
  const match = LINKEDIN_PATH.exec(parsed.path);
  if (!match) return null;
  return `https://www.linkedin.com/in/${match[1]}`;
}

/** An http(s) link safe to put behind a button (never javascript:, data:, ...), or null. */
export function safeWebLink(text: string): string | null {
  const value = text.trim();
  if (!/^https?:\/\//i.test(value) || FORBIDDEN_CHARS.test(value)) return null;
  try {
    const url = new URL(value);
    if (url.protocol !== "https:" && url.protocol !== "http:") return null;
    if (url.username || url.password) return null;
    return url.href;
  } catch {
    return null;
  }
}

export type ProfileLinkKind = "github" | "linkedin" | "portfolio";
export type ProfileLink = { kind: ProfileLinkKind; href: string; host: string };

function hostOf(href: string): string {
  return new URL(href).hostname.replace(/^www\./, "");
}

/**
 * The candidate's links from their answers, in a fixed order (GitHub,
 * LinkedIn, portfolio), at most one of each. An answer to the old combined
 * "Portfolio or LinkedIn URL" question counts as LinkedIn when it is a
 * LinkedIn profile, otherwise as the portfolio.
 */
export function profileLinksFromAnswers(answers: ApplicantAnswer[]): ProfileLink[] {
  const found = new Map<ProfileLinkKind, string>();
  for (const answer of answers) {
    if (typeof answer.value !== "string" || !answer.value.trim()) continue;
    const key = (answer.key || "").trim().toLowerCase();
    let kind: ProfileLinkKind | null = null;
    let href: string | null = null;
    if (key === GITHUB_KEY) {
      kind = "github";
      href = normaliseGithubUrl(answer.value);
    } else if (key === LINKEDIN_KEY) {
      kind = "linkedin";
      href = normaliseLinkedinUrl(answer.value);
    } else if (key === PORTFOLIO_KEY || key === LEGACY_PORTFOLIO_KEY) {
      const linkedin = key === LEGACY_PORTFOLIO_KEY ? normaliseLinkedinUrl(answer.value) : null;
      kind = linkedin ? "linkedin" : "portfolio";
      href = linkedin ?? safeWebLink(answer.value);
    }
    if (kind && href && !found.has(kind)) found.set(kind, href);
  }
  const order: ProfileLinkKind[] = ["github", "linkedin", "portfolio"];
  return order
    .filter((kind) => found.has(kind))
    .map((kind) => {
      const href = found.get(kind) as string;
      return { kind, href, host: hostOf(href) };
    });
}
