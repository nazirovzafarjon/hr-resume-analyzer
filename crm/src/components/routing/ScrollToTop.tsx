import { useEffect, useRef } from "react";
import { useLocation, useNavigationType } from "react-router-dom";
import { useLatestRef } from "../../hooks/useLatestRef";

/**
 * A new page starts at the top. Single-page navigation keeps the window's
 * scroll position by default, so opening a candidate from the bottom of a
 * long list used to land mid-way down their profile.
 *
 * Back/forward (POP) is left alone so the browser can restore where the user
 * was, and so is the very first render (a reload keeps its position).
 * Search-param changes (filters, pagination) do not count as a new page.
 */
export default function ScrollToTop() {
  const { pathname } = useLocation();
  const navigationType = useNavigationType();
  const navigationTypeRef = useLatestRef(navigationType);
  const firstRender = useRef(true);

  useEffect(() => {
    if (firstRender.current) {
      firstRender.current = false;
      return;
    }
    if (navigationTypeRef.current === "POP") return;
    window.scrollTo({ top: 0, left: 0 });
  }, [pathname, navigationTypeRef]);

  return null;
}
