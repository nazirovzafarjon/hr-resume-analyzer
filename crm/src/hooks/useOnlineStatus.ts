import { useSyncExternalStore } from "react";

function subscribe(onChange: () => void): () => void {
  window.addEventListener("online", onChange);
  window.addEventListener("offline", onChange);
  return () => {
    window.removeEventListener("online", onChange);
    window.removeEventListener("offline", onChange);
  };
}

function getSnapshot(): boolean {
  return navigator.onLine;
}

/** Without a navigator (SSR/prerender) assume a connection. */
function getServerSnapshot(): boolean {
  return true;
}

/**
 * Whether the browser reports a network connection. `navigator.onLine` can
 * claim "online" on a network that does not reach the internet, but "offline"
 * is reliable — which is the state the UI warns about.
 */
export function useOnlineStatus(): boolean {
  return useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
}
