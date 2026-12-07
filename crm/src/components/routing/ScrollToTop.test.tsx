import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
import ScrollToTop from "./ScrollToTop";

function Controls() {
  const navigate = useNavigate();
  return (
    <>
      <button onClick={() => navigate("/candidates/7")}>open</button>
      <button onClick={() => navigate("/candidates?page=2")}>page 2</button>
      <button onClick={() => navigate(-1)}>back</button>
    </>
  );
}

function renderAt(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <ScrollToTop />
      <Routes>
        <Route path="*" element={<Controls />} />
      </Routes>
    </MemoryRouter>,
  );
}

let scrollTo: ReturnType<typeof vi.fn>;

beforeEach(() => {
  scrollTo = vi.fn();
  vi.stubGlobal("scrollTo", scrollTo);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ScrollToTop", () => {
  it("leaves the first render alone (a reload keeps its position)", () => {
    renderAt("/candidates");
    expect(scrollTo).not.toHaveBeenCalled();
  });

  it("starts a newly opened page at the top", () => {
    renderAt("/candidates");
    fireEvent.click(screen.getByText("open"));
    expect(scrollTo).toHaveBeenCalledWith({ top: 0, left: 0 });
  });

  it("keeps the position for filter or pagination changes on the same page", () => {
    renderAt("/candidates");
    fireEvent.click(screen.getByText("page 2"));
    expect(scrollTo).not.toHaveBeenCalled();
  });

  it("lets back/forward restore where the user was", () => {
    renderAt("/candidates");
    fireEvent.click(screen.getByText("open"));
    scrollTo.mockClear();
    fireEvent.click(screen.getByText("back"));
    expect(scrollTo).not.toHaveBeenCalled();
  });
});
