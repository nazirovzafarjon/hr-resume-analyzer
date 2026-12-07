import { useCallback, useEffect, useRef } from "react";
import { useBlocker, type BlockerFunction } from "react-router-dom";
import { getToken } from "../auth/tokenStorage";

/**
 * Holds every in-app navigation away from a page with unsaved work (sidebar,
 * header, links, the Back button, browser Back/Forward) so the page can ask
 * what to do with it, and asks the browser to confirm a reload or closing
 * the tab.
 *
 * Returns the React Router blocker: while `blocker.state === "blocked"` the
 * page shows its own dialog and then calls `blocker.proceed()` (leave) or
 * `blocker.reset()` (stay).
 *
 * Not held: changes of the query string on the same page, navigations after
 * the session ended (sign-out, expired session: there is nothing to save
 * to any more), and the navigation the page starts itself right after
 * `allowNextNavigation()` (for example after saving).
 */
export function useLeaveGuard(hasUnsavedWork: boolean) {
  const bypassRef = useRef(false);

  const shouldBlock = useCallback<BlockerFunction>(
    ({ currentLocation, nextLocation }) =>
      hasUnsavedWork &&
      !bypassRef.current &&
      getToken() !== null &&
      currentLocation.pathname !== nextLocation.pathname,
    [hasUnsavedWork],
  );
  const blocker = useBlocker(shouldBlock);

  useEffect(() => {
    if (!hasUnsavedWork) return;
    function handleBeforeUnload(event: BeforeUnloadEvent) {
      // Browsers show their own fixed wording; the page cannot offer a draft here.
      event.preventDefault();
      event.returnValue = "";
    }
    window.addEventListener("beforeunload", handleBeforeUnload);
    return () => window.removeEventListener("beforeunload", handleBeforeUnload);
  }, [hasUnsavedWork]);

  /** The page leaves on purpose (after saving or creating): do not hold it. */
  const allowNextNavigation = useCallback(() => {
    bypassRef.current = true;
  }, []);

  return { blocker, allowNextNavigation };
}
