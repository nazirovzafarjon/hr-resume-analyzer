import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";

vi.mock("../../services/authService", () => ({
  register: vi.fn(),
  login: vi.fn(),
  logout: vi.fn(),
  verifyEmail: vi.fn(),
  resendVerification: vi.fn(),
  selectRole: vi.fn(),
  switchRole: vi.fn(),
  refreshTokens: vi.fn(),
  forgotPassword: vi.fn(),
  resetPassword: vi.fn(),
  skipPasswordReset: vi.fn(),
  verifyResetToken: vi.fn(),
  loginWithGoogle: vi.fn(),
}));

import * as authService from "../../services/authService";
import RegisterPage from "./RegisterPage";
import { renderWithProviders } from "../../test/utils";
import { ApiError } from "../../utils/apiError";

const mocked = vi.mocked(authService);

beforeEach(() => {
  vi.clearAllMocks();
});

async function renderPage() {
  renderWithProviders(<RegisterPage />, { path: "/register" });
  return {
    name: (await screen.findByLabelText(/full name/i)) as HTMLInputElement,
    email: screen.getByLabelText("Email") as HTMLInputElement,
    password: screen.getByLabelText("Password") as HTMLInputElement,
    confirm: screen.getByLabelText("Confirm Password") as HTMLInputElement,
    submit: () => screen.getByRole("button", { name: /create account/i }),
  };
}

function type(input: HTMLInputElement, value: string) {
  fireEvent.change(input, { target: { value } });
}

function requirementItems() {
  return Array.from(document.querySelectorAll(".requirements li"));
}

async function fillValidForm() {
  const form = await renderPage();
  type(form.name, "Jane Doe");
  type(form.email, "jane@example.com");
  type(form.password, "StrongPass123");
  type(form.confirm, "StrongPass123");
  return form;
}

describe("RegisterPage validation", () => {
  it("shows no errors and no ticked requirements on a fresh form", async () => {
    const form = await renderPage();

    expect(screen.queryByRole("alert")).toBeNull();
    expect(form.name.getAttribute("aria-required")).toBe("true");
    expect(requirementItems().map((item) => item.className)).toEqual([
      "is-pending",
      "is-pending",
    ]);
    // Looks disabled, yet stays focusable so a press can explain what is missing.
    expect(form.submit().getAttribute("aria-disabled")).toBe("true");
    expect((form.submit() as HTMLButtonElement).disabled).toBe(false);
  });

  it("waits for blur before showing an error, then updates it live", async () => {
    const form = await renderPage();

    type(form.email, "jane@");
    expect(screen.queryByText("Enter a valid email address.")).toBeNull();

    fireEvent.blur(form.email);
    expect(screen.getByText("Enter a valid email address.")).toBeTruthy();
    expect(form.email.getAttribute("aria-invalid")).toBe("true");
    const describedBy = form.email.getAttribute("aria-describedby") ?? "";
    expect(document.getElementById(describedBy)?.textContent).toBe(
      "Enter a valid email address.",
    );

    type(form.email, "jane@example.com");
    expect(screen.queryByText("Enter a valid email address.")).toBeNull();
    expect(form.email.className).toContain("field-input--valid");
  });

  it("ticks password requirements as the password grows and flags >72 chars", async () => {
    const form = await renderPage();

    type(form.password, "short");
    expect(requirementItems().map((item) => item.className)).toEqual(["is-pending", "is-met"]);

    type(form.password, "long enough");
    expect(requirementItems().map((item) => item.className)).toEqual(["is-met", "is-met"]);

    type(form.password, "x".repeat(73));
    expect(requirementItems().map((item) => item.className)).toEqual(["is-met", "is-failed"]);
    fireEvent.blur(form.password);
    expect(screen.getByText("Password must be at most 72 characters.")).toBeTruthy();
  });

  it("reports a confirmation mismatch", async () => {
    const form = await renderPage();
    type(form.password, "StrongPass123");
    type(form.confirm, "StrongPass124");
    fireEvent.blur(form.confirm);

    expect(screen.getByText("Passwords do not match")).toBeTruthy();
  });

  it("does not call the API for an incomplete form and focuses the first problem", async () => {
    const form = await renderPage();
    type(form.email, "jane@example.com");

    fireEvent.click(form.submit());

    expect(mocked.register).not.toHaveBeenCalled();
    expect(screen.getByText("Full name is required.")).toBeTruthy();
    expect(screen.getByText("Password is required.")).toBeTruthy();
    await waitFor(() => expect(document.activeElement).toBe(form.name));
  });
});

describe("RegisterPage submission", () => {
  it("sends once, shows the loading state and ignores a second submit", async () => {
    let resolve: (value: Awaited<ReturnType<typeof authService.register>>) => void = () => {};
    mocked.register.mockReturnValue(new Promise((r) => (resolve = r)));
    const form = await fillValidForm();

    expect(form.submit().getAttribute("aria-disabled")).toBeNull();
    fireEvent.click(form.submit());
    fireEvent.submit(form.name.form as HTMLFormElement);

    const busy = await screen.findByRole("button", { name: /creating account/i });
    expect(busy.getAttribute("aria-busy")).toBe("true");
    expect((busy as HTMLButtonElement).disabled).toBe(true);
    expect(form.email.disabled).toBe(true);
    expect(mocked.register).toHaveBeenCalledTimes(1);
    expect(mocked.register).toHaveBeenCalledWith({
      full_name: "Jane Doe",
      email: "jane@example.com",
      password: "StrongPass123",
    });

    resolve({
      message: "ok",
      email: "jane@example.com",
      requires_verification: true,
      verification_email_sent: true,
      email_delivery_error: null,
    });
    expect(await screen.findByText(/Please verify your email to continue/i)).toBeTruthy();
  });

  it("shows the server's reason when registration fails", async () => {
    mocked.register.mockRejectedValue(
      new ApiError(400, "A user with this email already exists"),
    );
    const form = await fillValidForm();

    fireEvent.click(form.submit());

    expect(await screen.findByText("A user with this email already exists")).toBeTruthy();
    expect(form.submit().getAttribute("aria-busy")).toBeNull();
  });
});

describe("Password visibility toggle", () => {
  it("reveals and hides the password with a translated, accessible label", async () => {
    const form = await renderPage();
    const [toggle] = screen.getAllByRole("button", { name: "Show password" });

    fireEvent.click(toggle);
    expect(form.password.type).toBe("text");
    expect(toggle.getAttribute("aria-label")).toBe("Hide password");

    fireEvent.click(toggle);
    expect(form.password.type).toBe("password");
  });
});
