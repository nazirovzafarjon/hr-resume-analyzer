import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import BrandLoader from "./BrandLoader";
import { LanguageProvider } from "../../contexts/LanguageContext";

function renderLoader(ui: React.ReactNode) {
  return render(<LanguageProvider>{ui}</LanguageProvider>);
}

describe("BrandLoader", () => {
  it("announces a translated loading state politely", async () => {
    renderLoader(<BrandLoader />);
    const text = await screen.findByText("Loading…");
    const status = screen.getByRole("status");
    expect(status.contains(text)).toBe(true);
    expect(status.getAttribute("aria-live")).toBe("polite");
    expect(text.className).toBe("sr-only");
  });

  it("shows a caption when one is given", () => {
    renderLoader(<BrandLoader label="Checking your invitation" />);
    expect(screen.getByText("Checking your invitation").className).toBe("brand-loader-label");
  });

  it("adds a calm hint when loading takes unusually long", async () => {
    renderLoader(<BrandLoader slowAfterMs={20} />);
    expect(await screen.findByText(/taking longer than usual/i)).toBeTruthy();
  });

  it("renders the animation only, without a live region, when decorative", () => {
    const { container } = renderLoader(<BrandLoader decorative />);
    expect(screen.queryByRole("status")).toBeNull();
    expect(container.querySelector(".brand-loader")?.getAttribute("aria-hidden")).toBe("true");
  });

  it("gives every instance its own clip path and gradient ids", () => {
    const { container } = renderLoader(
      <>
        <BrandLoader decorative />
        <BrandLoader decorative />
      </>,
    );
    const ids = Array.from(container.querySelectorAll("clipPath, linearGradient")).map((node) => node.id);
    expect(ids).toHaveLength(4);
    expect(new Set(ids).size).toBe(4);
    for (const id of ids) expect(id).toMatch(/^[a-zA-Z0-9_-]+$/);
  });
});
