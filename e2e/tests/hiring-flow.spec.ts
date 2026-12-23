import { expect, test, type Page } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { aiRequests, linkPath, uniqueEmail, waitForEmail } from "./support";

/**
 * The core hiring flow, end to end, through the real CRM, API, Celery worker,
 * database and file storage (AI provider and email are the stack's mocks):
 *
 *   HR signs up -> confirms the email -> creates a vacancy and its public form
 *   -> a candidate applies with a CV -> HR runs the AI analysis and sees the
 *   result -> HR uploads a CV and the candidate is emailed.
 */
const RESUME = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "fixtures", "resume.pdf");
/** The address printed in the fixture CV (the HR upload reads it from the text). */
const RESUME_EMAIL = "alex.tester@example.com";
const PASSWORD = "E2e-flow-Passw0rd!";
const POSITION = "Backend Developer";

test.describe.configure({ mode: "serial" });

let hrEmail: string;
let applyPath: string;

test.describe("hiring flow", () => {
  let page: Page;

  test.beforeAll(async ({ browser }) => {
    page = await browser.newPage();
  });

  test.afterAll(async () => {
    await page.close();
  });

  test("HR signs up and confirms the email from the verification message", async ({ request }) => {
    hrEmail = uniqueEmail("hr");
    await page.goto("/register");
    await page.getByLabel("Full Name").fill("E2E Recruiter");
    await page.getByLabel("Email").fill(hrEmail);
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await page.getByLabel("Confirm Password").fill(PASSWORD);
    await page.getByRole("button", { name: "Create Account" }).click();
    await expect(page.getByText("Please verify your email to continue")).toBeVisible();

    const email = await waitForEmail(request, hrEmail, /verify your email/i);
    await page.goto(linkPath(email, "/verify-email"));
    await page.getByRole("button", { name: /complete registration/i }).click();
    await expect(page).toHaveURL(/\/dashboard$/);
    await expect(page.getByRole("button", { name: "Account: E2E Recruiter" })).toBeVisible();
  });

  test("HR creates a vacancy and publishes its application form", async () => {
    await page.goto("/jobs/create");
    await page.getByLabel("Company name").fill("E2E Corp");
    await page.getByLabel("Position").fill(POSITION);
    await page.getByLabel("Description").fill("Build the hiring platform API.");
    await page.getByLabel("Required experience").fill("3+ years");
    const skill = page.getByPlaceholder("Python, FastAPI, …");
    await skill.fill("Python");
    await skill.press("Enter");
    await page.getByRole("button", { name: "English", exact: true }).click();
    await page.getByRole("button", { name: "Continue without AI" }).click();

    await page.getByRole("button", { name: "Create Job & Share Link" }).click();
    await expect(page.getByText(`Application link is live for "${POSITION}"`)).toBeVisible();
    const href = await page.getByRole("link", { name: "Open Application" }).getAttribute("href");
    applyPath = new URL(href!).pathname;
    expect(applyPath).toMatch(/^\/apply\/[\w-]+$/);
  });

  test("a candidate applies through the public link with a CV", async ({ browser }) => {
    // A separate, signed-out browser: the candidate is a guest.
    const guest = await browser.newContext();
    const apply = await guest.newPage();
    await apply.goto(applyPath);
    await expect(apply.getByRole("heading", { name: POSITION })).toBeVisible();
    await apply.getByRole("textbox", { name: "Full name" }).fill("Alex Applicant");
    await apply.getByRole("textbox", { name: "Email" }).fill(uniqueEmail("applicant"));
    await apply.locator("input[type=file]").setInputFiles(RESUME);
    await expect(apply.getByText("resume.pdf")).toBeVisible();
    await apply.getByRole("checkbox", { name: /processing of my personal data/ }).check();
    await apply.getByRole("button", { name: "Submit Application" }).click();
    await expect(apply.getByText("Application submitted successfully")).toBeVisible();
    await guest.close();
  });

  test("HR runs the AI analysis and sees the result", async ({ request }) => {
    await page.goto("/applications");
    const row = page.getByRole("row", { name: /Alex Applicant/ });
    await expect(row).toContainText("Not analyzed");
    await row.getByRole("link", { name: "View" }).click();
    await expect(page.getByRole("heading", { name: "Alex Applicant" })).toBeVisible();

    await page.getByRole("button", { name: "Run AI Analysis" }).first().click();
    // Queued to the Celery worker; the page shows the stored result when done.
    await expect(page.getByText("AI recommendation: Hire")).toBeVisible({ timeout: 45_000 });
    await expect(page.getByText("87%").first()).toBeVisible();
    // Model and prompt version that produced the score, and what the score is not.
    await expect(page.getByText("e2e-model · application@v2")).toBeVisible();
    await expect(page.getByText(/not the chance that the candidate will succeed/)).toBeVisible();

    // The CV's text (read from the uploaded PDF) reached the model.
    const analysis = (await aiRequests(request)).filter((r) => r.kind === "application_analysis");
    expect(analysis.at(-1)?.prompt).toContain("PostgreSQL");
    expect(analysis.at(-1)?.prompt).toContain("Alex Tester");
  });

  test("HR uploads a CV and the candidate is emailed", async ({ request }) => {
    await page.goto("/applications");
    await page.getByRole("button", { name: "Upload CV" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.locator("input[type=file]").setInputFiles(RESUME);
    await dialog.getByRole("button", { name: "Read CV" }).click();

    // The AI-read draft: name from the model, email and phone from the text.
    await expect(dialog.getByRole("heading", { name: "Check the draft" })).toBeVisible();
    await expect(dialog.getByRole("textbox", { name: "Full name" })).toHaveValue("Alex Tester");
    await expect(dialog.getByRole("textbox", { name: "Email" })).toHaveValue(RESUME_EMAIL);
    const notify = dialog.getByRole("checkbox", { name: /email the candidate/i });
    await notify.check();
    await dialog.getByRole("button", { name: "Save application" }).click();
    await expect(dialog).toBeHidden();

    // Outbox -> Celery -> "Resend": the candidate hears that the CV is in review.
    const email = await waitForEmail(request, RESUME_EMAIL, new RegExp(`${POSITION}.*is being reviewed`));
    expect(email.html).toContain(POSITION);
  });
});
