/**
 * App-wide "something the user is waiting for is in flight" counter.
 *
 * API requests (apiClient) and route code-splitting (the Suspense fallback)
 * report here, and <TopProgressBar /> shows one thin bar for all of them, so
 * every page gets the same loading feedback without wiring anything up.
 *
 * Background traffic (polling, badges, live widgets that show their own
 * state) passes `background: true` to apiRequest and is not counted: a bar
 * that flickers every few seconds on its own would teach users to ignore it.
 */

type Listener = () => void;

let active = 0;
const listeners = new Set<Listener>();

function emit(): void {
  listeners.forEach((listener) => listener());
}

/**
 * Mark the start of a piece of work. Returns the function that ends it; it is
 * idempotent, so a cleanup that runs twice can never push the count below
 * the number of tasks really in flight.
 */
export function beginActivity(): () => void {
  active += 1;
  emit();
  let ended = false;
  return () => {
    if (ended) return;
    ended = true;
    active = Math.max(0, active - 1);
    emit();
  };
}

/** Number of tasks in flight right now. */
export function getActivityCount(): number {
  return active;
}

/** Subscribe to changes of the count (useSyncExternalStore-compatible). */
export function subscribeActivity(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
