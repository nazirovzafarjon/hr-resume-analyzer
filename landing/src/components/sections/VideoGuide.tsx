import { useCallback, useEffect, useRef, useState } from "react";
import SectionHeader from "../ui/SectionHeader";
import { useI18n } from "../../i18n";
import tour from "./product-tour.json";

/**
 * The product tour (scripts/demo-videos/tour): one motion-designed video per
 * landing language in public/videos/tour/, all on the same timeline, so the
 * chapter times in product-tour.json fit every language and switching the
 * language picks up at the same moment.
 */
const CHAPTERS = tour.chapters;
const DURATION = tour.duration;

const RESUME_KEY = "yollab-tour-position";

const chapterEnd = (i: number) => (i + 1 < CHAPTERS.length ? CHAPTERS[i + 1] : DURATION);

function clock(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** Visitors who asked for less motion or less data get no autoplay. */
function autoplayAllowed(): boolean {
  if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return false;
  const connection = (navigator as Navigator & { connection?: { saveData?: boolean } }).connection;
  return !connection?.saveData;
}

/**
 * "See it in the product": the tour video with a chapter list. Not even the
 * poster loads until the player comes near the viewport; it then plays muted
 * while in view (browsers block autoplay with sound) and pauses when scrolled
 * away. The video has background music: the start button plays it with sound,
 * and while it plays muted a "sound on" button unmutes it. A chapter button
 * jumps to that part; a pause by the visitor stops autoplay. If the video
 * cannot load (offline, a 4xx/5xx, a file the browser cannot decode), the
 * player says so and offers a retry instead of a start button that does nothing.
 */
export default function VideoGuide() {
  const { t, language } = useI18n();
  const copy = t.videoGuide;
  const videoRef = useRef<HTMLVideoElement>(null);
  const screenRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLOListElement>(null);
  const [loaded, setLoaded] = useState(false);
  const [started, setStarted] = useState(false);
  const [time, setTime] = useState(0);
  const [muted, setMuted] = useState(true);
  const [failed, setFailed] = useState(false);

  const userPaused = useRef(false);
  const autoPausing = useRef(false);
  const inView = useRef(false);
  // Position to apply once the video has loaded (a chapter chosen early, a
  // deep link or a language switch).
  const pending = useRef<{ at: number; play: boolean; sound?: boolean } | null>(null);

  const src = `/videos/tour/yollab-tour-${language}.mp4`;
  const poster = `/videos/tour/yollab-tour-${language}.jpg`;

  let active = 0;
  CHAPTERS.forEach((start, i) => {
    if (time >= start - 0.05) active = i;
  });

  // Autoplay and chapter jumps keep the current sound setting (muted until the
  // visitor turns sound on); the start button, a click, may play with sound.
  const play = useCallback((sound = false) => {
    const video = videoRef.current;
    if (!video) return;
    if (sound) video.muted = false;
    video.play().catch(() => {
      if (!sound) return;
      video.muted = true;
      video.play().catch(() => {});
    });
  }, []);

  // Load near the viewport, play in view, pause out of view.
  useEffect(() => {
    const screen = screenRef.current;
    if (!screen || typeof IntersectionObserver === "undefined") {
      setLoaded(true);
      return;
    }
    const near = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setLoaded(true);
          near.disconnect();
        }
      },
      { rootMargin: "400px 0px" },
    );
    const visible = new IntersectionObserver(
      ([entry]) => {
        const video = videoRef.current;
        inView.current = entry.intersectionRatio >= 0.55;
        if (!video) return;
        if (inView.current && video.paused && !userPaused.current && autoplayAllowed()) play();
        else if (entry.intersectionRatio < 0.2 && !video.paused) {
          autoPausing.current = true;
          video.pause();
        }
      },
      { threshold: [0, 0.2, 0.55, 0.8] },
    );
    near.observe(screen);
    visible.observe(screen);
    return () => {
      near.disconnect();
      visible.disconnect();
    };
  }, [play]);

  // Start where the visitor left off: a deep link such as /ru/?t=42#video-guide,
  // or the position before switching the page language (each language is
  // its own page, so the switch is a navigation).
  useEffect(() => {
    let at = Number(new URLSearchParams(window.location.search).get("t"));
    if (!(at > 0)) {
      try {
        const saved = JSON.parse(sessionStorage.getItem(RESUME_KEY) || "null") as { t: number; ts: number } | null;
        if (saved && Date.now() - saved.ts < 120_000) at = saved.t;
      } catch {
        /* no saved position */
      }
    }
    if (at > 0 && at < DURATION - 1) {
      pending.current = { at, play: false };
      setTime(at);
      setLoaded(true);
    }
  }, []);

  const saved = useRef(0);
  function onTimeUpdate(now: number) {
    setTime(now);
    if (Math.abs(now - saved.current) < 1) return;
    saved.current = now;
    try {
      sessionStorage.setItem(RESUME_KEY, JSON.stringify({ t: now, ts: Date.now() }));
    } catch {
      /* private mode */
    }
  }

  function onLoadedMetadata() {
    const video = videoRef.current;
    const next = pending.current;
    if (!video) return;
    pending.current = null;
    if (next) {
      video.currentTime = next.at;
      setTime(next.at);
    }
    if (next?.play || (inView.current && !userPaused.current && autoplayAllowed())) play(next?.sound);
  }

  // Fetch the video again after a failed load and play from `at` once it has
  // loaded (onLoadedMetadata applies the pending position).
  function reload(at: number, sound: boolean) {
    const video = videoRef.current;
    setFailed(false);
    userPaused.current = false;
    pending.current = { at, play: true, sound };
    if (video && loaded) video.load();
    else setLoaded(true);
  }

  function jump(index: number) {
    const at = CHAPTERS[index] + 0.01;
    userPaused.current = false;
    const video = videoRef.current;
    setTime(at);
    if (failed) {
      reload(at, false);
      return;
    }
    if (!video || !loaded || video.readyState < 1) {
      pending.current = { at, play: true };
      setLoaded(true);
      return;
    }
    video.currentTime = at;
    play();
  }

  // Keep the active chapter visible in the phone layout's horizontal strip,
  // without scrolling the page itself.
  useEffect(() => {
    const list = listRef.current;
    const item = list?.children[active] as HTMLElement | undefined;
    if (!list || !item || list.scrollWidth <= list.clientWidth) return;
    const left = item.offsetLeft - (list.clientWidth - item.offsetWidth) / 2;
    list.scrollTo({ left, behavior: "smooth" });
  }, [active]);

  const chapters = copy.chapters;

  return (
    <section id="video-guide" className="section" aria-labelledby="video-guide-title">
      <div className="container">
        <SectionHeader id="video-guide-title" eyebrow={copy.eyebrow} title={copy.title} subtitle={copy.subtitle} />

        <div className="tour" data-reveal>
          <div className="tour-player">
            <div className="tour-screen" ref={screenRef}>
              <video
                ref={videoRef}
                src={loaded ? src : undefined}
                poster={loaded ? poster : undefined}
                controls={started}
                muted
                playsInline
                preload={loaded ? "metadata" : "none"}
                width={1920}
                height={1080}
                aria-label={`${copy.title} — ${chapters[active].title}`}
                onLoadedMetadata={onLoadedMetadata}
                onError={(event) => {
                  if (event.currentTarget.error) setFailed(true);
                }}
                onTimeUpdate={(event) => onTimeUpdate(event.currentTarget.currentTime)}
                onVolumeChange={(event) => setMuted(event.currentTarget.muted)}
                onPlay={() => {
                  setStarted(true);
                  userPaused.current = false;
                }}
                onPause={() => {
                  if (autoPausing.current) autoPausing.current = false;
                  else if (!videoRef.current?.ended) userPaused.current = true;
                }}
                onEnded={() => {
                  // Watched to the end: don't start over on the next scroll past.
                  userPaused.current = true;
                  try {
                    sessionStorage.removeItem(RESUME_KEY);
                  } catch {
                    /* private mode */
                  }
                }}
              />
              {failed && (
                <div className="tour-error">
                  <p role="alert">{copy.loadError}</p>
                  <button
                    type="button"
                    className="tour-retry"
                    // A click is a gesture, so the retry may play with sound,
                    // unless the visitor was already watching it muted.
                    onClick={() => reload(time, !started || !muted)}
                  >
                    {copy.retry}
                  </button>
                </div>
              )}
              {!failed && started && muted && (
                <button
                  type="button"
                  className="tour-sound"
                  onClick={() => {
                    const video = videoRef.current;
                    if (video) video.muted = false;
                  }}
                >
                  {copy.soundOn}
                </button>
              )}
              {!failed && !started && (
                <button
                  type="button"
                  className="tour-start"
                  onClick={() => {
                    userPaused.current = false;
                    if (!loaded) {
                      pending.current = { at: 0, play: true, sound: true };
                      setLoaded(true);
                    } else play(true);
                  }}
                >
                  <span>
                    {copy.play} · {clock(DURATION)}
                  </span>
                </button>
              )}
            </div>
            <div className="tour-timeline" aria-hidden="true">
              {CHAPTERS.map((start, i) => {
                const end = chapterEnd(i);
                const fill = Math.min(1, Math.max(0, (time - start) / (end - start)));
                return (
                  <span key={start} style={{ flexGrow: end - start }}>
                    <i style={{ transform: `scaleX(${fill})` }} />
                  </span>
                );
              })}
            </div>
            <p className="tour-note">{copy.note}</p>
          </div>

          <nav className="tour-chapters" aria-label={copy.chaptersLabel}>
            <ol ref={listRef}>
              {chapters.map((chapter, i) => {
                const current = i === active && (started || time > 0);
                return (
                  <li key={chapter.title}>
                    <button
                      type="button"
                      className={`tour-chapter${current ? " is-active" : ""}`}
                      aria-current={current ? "true" : undefined}
                      onClick={() => jump(i)}
                    >
                      <span className="tour-chapter-num">{String(i + 1).padStart(2, "0")}</span>
                      <span className="tour-chapter-body">
                        <span className="tour-chapter-title">{chapter.title}</span>
                        <span className="tour-chapter-text">{chapter.text}</span>
                      </span>
                      <span className="tour-chapter-time">{clock(CHAPTERS[i])}</span>
                    </button>
                  </li>
                );
              })}
            </ol>
          </nav>
        </div>
      </div>
    </section>
  );
}
