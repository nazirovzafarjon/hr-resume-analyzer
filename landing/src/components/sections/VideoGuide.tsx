import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { ArrowRight, Play } from "lucide-react";
import SectionHeader from "../ui/SectionHeader";
import { useI18n } from "../../i18n";

/**
 * One recorded walkthrough per HR-panel menu (scripts/demo-videos). Files live
 * in public/videos/<id>.mp4 with a <id>.jpg poster; the order here matches
 * `t.videoGuide.videos`.
 */
const VIDEOS = [
  { id: "01-boshqaruv-paneli", group: 0, duration: "0:43" },
  { id: "02-vakansiya-yaratish", group: 1, duration: "1:17" },
  { id: "03-ishlar", group: 1, duration: "0:42" },
  { id: "04-arizalar", group: 1, duration: "0:52" },
  { id: "05-ai-tahlil", group: 1, duration: "0:48" },
  { id: "06-nomzodlar", group: 1, duration: "0:35" },
  { id: "07-suhbatlar", group: 1, duration: "0:42" },
  { id: "08-tahlil", group: 2, duration: "0:35" },
  { id: "09-sozlamalar", group: 3, duration: "0:43" },
] as const;

/**
 * "See it in the product": a tab per CRM menu and one player. Only the chosen
 * video has a source and it uses preload="none", so nothing heavier than a
 * poster image loads until the visitor presses play.
 */
export default function VideoGuide() {
  const { t } = useI18n();
  const copy = t.videoGuide;
  const [active, setActive] = useState(0);
  const videoRef = useRef<HTMLVideoElement>(null);
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);
  // Keep playing across tabs only once the visitor has started a video.
  const engaged = useRef(false);

  const current = VIDEOS[active];
  const item = copy.videos[active];

  // A new video element mounts per tab (keyed by id); keep playing if the
  // visitor was already watching.
  useEffect(() => {
    if (engaged.current) videoRef.current?.play().catch(() => {});
  }, [active]);

  function select(index: number, focus = false) {
    const next = (index + VIDEOS.length) % VIDEOS.length;
    setActive(next);
    if (focus) tabRefs.current[next]?.focus();
  }

  function onTabKey(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const keys: Record<string, number> = {
      ArrowDown: index + 1,
      ArrowRight: index + 1,
      ArrowUp: index - 1,
      ArrowLeft: index - 1,
      Home: 0,
      End: VIDEOS.length - 1,
    };
    if (event.key in keys) {
      event.preventDefault();
      select(keys[event.key], true);
    }
  }

  return (
    <section id="video-guide" className="section section--alt" aria-labelledby="video-guide-title">
      <div className="container">
        <SectionHeader id="video-guide-title" eyebrow={copy.eyebrow} title={copy.title} subtitle={copy.subtitle} />

        <div className="video-guide" data-reveal>
          <div className="video-guide-tabs" role="tablist" aria-label={copy.listLabel} aria-orientation="vertical">
            {VIDEOS.map((video, index) => {
              const showGroup = index === 0 || VIDEOS[index - 1].group !== video.group;
              const selected = index === active;
              return (
                <div key={video.id} className="video-guide-tab-wrap">
                  {showGroup && <p className="video-guide-group">{copy.groups[video.group]}</p>}
                  <button
                    ref={(el) => {
                      tabRefs.current[index] = el;
                    }}
                    type="button"
                    role="tab"
                    id={`video-tab-${video.id}`}
                    aria-selected={selected}
                    aria-controls="video-guide-panel"
                    tabIndex={selected ? 0 : -1}
                    className={`video-guide-tab${selected ? " is-active" : ""}`}
                    onClick={() => select(index)}
                    onKeyDown={(event) => onTabKey(event, index)}
                  >
                    <span className="video-guide-tab-title">{copy.videos[index].title}</span>
                    <span className="video-guide-tab-time">{video.duration}</span>
                    <span className="video-guide-tab-text">{copy.videos[index].short}</span>
                  </button>
                </div>
              );
            })}
          </div>

          <div
            id="video-guide-panel"
            className="video-guide-panel"
            role="tabpanel"
            aria-labelledby={`video-tab-${current.id}`}
          >
            <div className="video-guide-screen">
              <video
                key={current.id}
                ref={videoRef}
                src={`/videos/${current.id}.mp4`}
                poster={`/videos/${current.id}.jpg`}
                controls
                playsInline
                preload="none"
                width={1280}
                height={720}
                aria-label={`${item.title} — ${copy.eyebrow}`}
                onPlay={() => {
                  engaged.current = true;
                }}
                onEnded={() => {
                  if (active < VIDEOS.length - 1) select(active + 1);
                }}
              />
            </div>
            <div className="video-guide-meta">
              <div className="video-guide-copy">
                <h3>
                  <Play size={16} aria-hidden="true" />
                  {item.title}
                </h3>
                <p>{item.text}</p>
              </div>
              {active < VIDEOS.length - 1 && (
                <button type="button" className="btn btn--secondary video-guide-next" onClick={() => select(active + 1)}>
                  {copy.next}
                  <ArrowRight size={16} aria-hidden="true" />
                </button>
              )}
            </div>
            <p className="video-guide-note">{copy.note}</p>
          </div>
        </div>
      </div>
    </section>
  );
}
