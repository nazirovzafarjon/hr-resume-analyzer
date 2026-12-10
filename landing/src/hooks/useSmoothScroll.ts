import { useEffect } from "react";

/** Share of the remaining distance covered per 16.7 ms frame (frame-rate independent). */
const EASE = 0.12;
/** Stop animating once the page is this close (px) to the target. */
const EPSILON = 0.5;
/** Pixels per "line" / "page" for wheels that report lines or pages. */
const LINE_PX = 16;

/** True when an ancestor can scroll vertically by itself (textarea, menu list…). */
function insideOwnScroller(start: EventTarget | null, deltaY: number): boolean {
  let el = start instanceof Element ? start : null;
  while (el && el !== document.body && el !== document.documentElement) {
    const { overflowY } = getComputedStyle(el);
    if ((overflowY === "auto" || overflowY === "scroll") && el.scrollHeight > el.clientHeight) {
      const atTop = el.scrollTop <= 0;
      const atBottom = el.scrollTop + el.clientHeight >= el.scrollHeight - 1;
      if ((deltaY < 0 && !atTop) || (deltaY > 0 && !atBottom)) return true;
    }
    el = el.parentElement;
  }
  return false;
}

/**
 * Inertial mouse-wheel scrolling for the page. A notched wheel normally jumps
 * the page in coarse steps; here each wheel tick only moves a target and the
 * page eases toward it every frame, which reads as one smooth glide.
 *
 * Deliberately conservative: it does nothing for touch/coarse pointers (native
 * momentum is already smooth), reduced-motion users, pinch-zoom (ctrl+wheel),
 * horizontal gestures, or wheels over an element that scrolls on its own.
 * Keyboard, scrollbar drags and anchor links stay native and the animation
 * re-syncs to wherever they leave the page.
 */
export function useSmoothScroll() {
  useEffect(() => {
    const fine = window.matchMedia("(hover: hover) and (pointer: fine)").matches;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (!fine || reduced) return;

    const root = document.documentElement;
    const maxScroll = () => Math.max(0, root.scrollHeight - window.innerHeight);
    const clamp = (y: number) => Math.min(Math.max(y, 0), maxScroll());

    let current = window.scrollY;
    let target = current;
    let frame = 0;
    let last = 0;
    let animating = false;

    const step = (now: number) => {
      const dt = Math.min(now - last, 50) / 16.667;
      last = now;
      const next = current + (target - current) * (1 - Math.pow(1 - EASE, dt));
      if (Math.abs(target - next) < EPSILON) {
        current = target;
        animating = false;
      } else {
        current = next;
      }
      // `instant` overrides the CSS `scroll-behavior: smooth` used for anchors.
      window.scrollTo({ top: current, behavior: "instant" });
      frame = animating ? requestAnimationFrame(step) : 0;
    };

    const onWheel = (event: WheelEvent) => {
      if (event.defaultPrevented || event.ctrlKey || event.shiftKey || event.metaKey) return;
      if (Math.abs(event.deltaY) <= Math.abs(event.deltaX)) return;
      if (insideOwnScroller(event.target, event.deltaY)) return;

      const unit =
        event.deltaMode === WheelEvent.DOM_DELTA_LINE
          ? LINE_PX
          : event.deltaMode === WheelEvent.DOM_DELTA_PAGE
            ? window.innerHeight
            : 1;

      if (!animating) {
        current = window.scrollY;
        target = current;
      }
      const next = clamp(target + event.deltaY * unit);
      // At the very top/bottom let the browser handle it (scroll chaining, overscroll).
      if (next === target && (next === 0 || next === maxScroll())) return;

      event.preventDefault();
      target = next;
      if (!animating) {
        animating = true;
        last = performance.now();
        frame = requestAnimationFrame(step);
      }
    };

    // Anything that is not our own animation (keys, scrollbar, anchors) moves
    // the page natively: adopt its position so the next wheel tick starts there.
    const onScroll = () => {
      if (animating) return;
      current = window.scrollY;
      target = current;
    };

    // A click/keypress during a glide should take over immediately.
    const cancel = () => {
      if (!animating) return;
      animating = false;
      cancelAnimationFrame(frame);
      frame = 0;
      current = window.scrollY;
      target = current;
    };

    window.addEventListener("wheel", onWheel, { passive: false });
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("keydown", cancel);
    window.addEventListener("pointerdown", cancel);

    return () => {
      window.removeEventListener("wheel", onWheel);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("keydown", cancel);
      window.removeEventListener("pointerdown", cancel);
      cancelAnimationFrame(frame);
    };
  }, []);
}
