import { expect, type APIRequestContext } from "@playwright/test";

/** A message the stack sent, as the mail catcher (e2e/mock-services) stored it. */
export type CaughtEmail = { to: string[]; subject: string; html: string; text: string };

/** What the backend asked the mock AI provider. */
export type AIRequest = { kind: "application_analysis" | "cv_parse" | "other"; prompt: string };

const MOCK = "/__e2e/mock";

/** Wait for the email to `to` whose subject matches, and return it. */
export async function waitForEmail(
  request: APIRequestContext,
  to: string,
  subject: RegExp,
): Promise<CaughtEmail> {
  let found: CaughtEmail | undefined;
  await expect
    .poll(
      async () => {
        const response = await request.get(`${MOCK}/emails?to=${encodeURIComponent(to)}`);
        const emails = (await response.json()) as CaughtEmail[];
        found = emails.find((email) => subject.test(email.subject));
        return found?.subject ?? null;
      },
      { message: `email to ${to} matching ${subject}`, timeout: 30_000 },
    )
    .not.toBeNull();
  return found!;
}

export async function aiRequests(request: APIRequestContext): Promise<AIRequest[]> {
  return (await (await request.get(`${MOCK}/ai/requests`)).json()) as AIRequest[];
}

/**
 * The path (and query) of the first link in an email whose path starts with
 * `pathPrefix`. Emails carry FRONTEND_BASE_URL; the tests open the path on
 * their own base URL so they work from the host and from a container alike.
 */
export function linkPath(email: CaughtEmail, pathPrefix: string): string {
  for (const [, href] of email.html.matchAll(/href="([^"]+)"/g)) {
    const url = new URL(href.replaceAll("&amp;", "&"));
    if (url.pathname.startsWith(pathPrefix)) return url.pathname + url.search;
  }
  throw new Error(`no ${pathPrefix} link in "${email.subject}"`);
}

/** A unique address per run, so reruns against one stack never collide. */
export function uniqueEmail(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.floor(Math.random() * 1e6)}@example.com`;
}
