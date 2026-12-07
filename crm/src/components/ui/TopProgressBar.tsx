import { useEffect, useRef } from "react";
import { getActivityCount, subscribeActivity } from "../../utils/activity";

/** Work that finishes sooner than this never shows the bar (no flicker). */
export const PROGRESS_SHOW_DELAY_MS = 200;
/** How long the completed bar stays before it fades out and resets. */
const FINISH_MS = 450;
const TRICKLE_MS = 250;
/** The bar creeps toward this while work is in flight; only "done" fills it. */
const TRICKLE_CEILING = 0.92;

type Phase = "idle" | "pending" | "running" | "finishing";

/**
 * Thin brand-orange bar at the very top of the window, shown while the user
 * waits on something: a page's code loading, or any API request that is not
 * background traffic (see utils/activity.ts). It creeps forward while work is
 * in flight, fills when everything settles, then fades out.
 *
 * Driven straight through the DOM from the activity store: it ticks several
 * times a second and must not re-render React on every tick. Decorative for
 * assistive tech: busy regions and live regions carry the real state.
 */
export default function TopProgressBar() {
  const barRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const bar = barRef.current;
    if (!bar) return;

    let phase: Phase = "idle";
    let progress = 0;
    let showTimer: number | undefined;
    let trickleTimer: number | undefined;
    let finishTimer: number | undefined;

    const paint = (state: "idle" | "active" | "done") => {
      bar.dataset.state = state;
      bar.style.transform = `translateX(${(progress - 1) * 100}%)`;
    };

    const run = () => {
      phase = "running";
      progress = 0.1;
      paint("active");
      trickleTimer = window.setInterval(() => {
        progress += (TRICKLE_CEILING - progress) * 0.1;
        paint("active");
      }, TRICKLE_MS);
    };

    const reset = () => {
      phase = "idle";
      progress = 0;
      paint("idle");
      // New work may have started while the bar was finishing.
      if (getActivityCount() > 0) update();
    };

    function update() {
      const busy = getActivityCount() > 0;
      if (busy && phase === "idle") {
        phase = "pending";
        showTimer = window.setTimeout(run, PROGRESS_SHOW_DELAY_MS);
      } else if (!busy && phase === "pending") {
        window.clearTimeout(showTimer);
        phase = "idle";
      } else if (!busy && phase === "running") {
        window.clearInterval(trickleTimer);
        phase = "finishing";
        progress = 1;
        paint("done");
        finishTimer = window.setTimeout(reset, FINISH_MS);
      }
    }

    paint("idle");
    update();
    const unsubscribe = subscribeActivity(update);
    return () => {
      unsubscribe();
      window.clearTimeout(showTimer);
      window.clearInterval(trickleTimer);
      window.clearTimeout(finishTimer);
    };
  }, []);

  return (
    <div className="top-progress" aria-hidden="true">
      <div ref={barRef} className="top-progress-bar" data-testid="top-progress-bar" />
    </div>
  );
}
