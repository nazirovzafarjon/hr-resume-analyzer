import { useEffect } from "react";

/**
 * While `when` is true, closing the tab, reloading or leaving the site asks
 * the browser's own "Leave site? Changes you made may not be saved" question,
 * so a half-written vacancy is not lost to a stray Ctrl+R. In-app navigation
 * is guarded separately (BackButton's confirmation, or useLeaveGuard, which
 * also includes this warning).
 */
export function useUnsavedChangesWarning(when: boolean): void {
  useEffect(() => {
    if (!when) return;
    function handleBeforeUnload(event: BeforeUnloadEvent) {
      event.preventDefault();
      // Older Safari/Chromium only show the prompt when returnValue is set.
      event.returnValue = "";
    }
    window.addEventListener("beforeunload", handleBeforeUnload);
    return () => window.removeEventListener("beforeunload", handleBeforeUnload);
  }, [when]);
}
