import { useCallback, useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import {
  AlarmClock,
  AlertTriangle,
  ArrowRightLeft,
  Bell,
  BriefcaseBusiness,
  CalendarCheck,
  CalendarClock,
  CalendarCog,
  CalendarMinus,
  CalendarPlus,
  CalendarX,
  Check,
  CheckCheck,
  FilePen,
  FilePlus2,
  FileX2,
  Inbox,
  Layers,
  PencilLine,
  Send,
  ShieldAlert,
  Sparkles,
  Trash2,
  Unlink,
  UserCheck,
  UserPlus,
  type LucideIcon,
} from "lucide-react";
import { useLanguage } from "../../contexts/LanguageContext";
import { useToast, type ToastTone } from "../../contexts/ToastContext";
import { useLatestRef } from "../../hooks/useLatestRef";
import {
  clearReadNotifications,
  markAllNotificationsAsRead,
  markNotificationAsRead,
  refreshNotifications,
  subscribeNotificationArrivals,
  useNotifications,
} from "../../hooks/useNotifications";
import {
  fetchNotificationPage,
  formatBadgeCount,
  notificationTarget,
  notificationTone,
  type NotificationTone,
} from "../../services/notificationsService";
import { dayGroup, notificationText, relativeTime, type DayGroup } from "../../utils/notificationText";
import type { NotificationItem, NotificationType } from "../../types/notification";

const ICONS: Record<NotificationType, LucideIcon> = {
  application_received: UserPlus,
  application_created: FilePlus2,
  application_status_changed: ArrowRightLeft,
  application_updated: FilePen,
  application_deleted: FileX2,
  candidate_converted: UserCheck,
  ai_analysis_completed: Sparkles,
  ai_analysis_failed: AlertTriangle,
  ai_batch_started: Layers,
  ai_batch_completed: Sparkles,
  job_created: BriefcaseBusiness,
  job_updated: PencilLine,
  job_deleted: Trash2,
  interview_scheduled: CalendarPlus,
  interview_rescheduled: CalendarClock,
  interview_updated: CalendarCog,
  interview_completed: CalendarCheck,
  interview_cancelled: CalendarX,
  interview_deleted: CalendarMinus,
  interview_upcoming: AlarmClock,
  password_changed: ShieldAlert,
  telegram_linked: Send,
  telegram_unlinked: Unlink,
};

/** Pop-up tone for an arriving event. */
const TOAST_TONES: Record<NotificationTone, ToastTone> = {
  success: "success",
  ai: "success",
  danger: "warning",
  warning: "warning",
  info: "info",
  brand: "info",
  neutral: "info",
};

/** More arrivals than this at once become one "N new notifications" pop-up. */
const MAX_POPUPS = 3;
const GROUP_ORDER: DayGroup[] = ["today", "yesterday", "earlier"];

type Tab = "all" | "unread";

function NotificationIcon({ type, size = 16 }: { type: NotificationType; size?: number }) {
  const Icon = ICONS[type];
  return (
    <span className={`notification-icon notification-icon--${notificationTone(type)}`} aria-hidden="true">
      <Icon size={size} />
    </span>
  );
}

/** Newest first, one row per id (the live summary wins over older pages). */
function mergeItems(recent: NotificationItem[], older: NotificationItem[]): NotificationItem[] {
  const byId = new Map<number, NotificationItem>();
  for (const item of older) byId.set(item.id, item);
  for (const item of recent) byId.set(item.id, item);
  return [...byId.values()].sort((a, b) => b.id - a.id);
}

/**
 * Header bell and notification inbox.
 *
 * - The badge counts unread events; the bell rings when that number grows.
 * - Events that arrive while the panel is closed (unread, done by someone or
 *   something else) also pop up as toasts with a "View" button.
 * - The panel is a non-modal dialog: All / Unread tabs, events grouped by
 *   day, "Mark all as read", "Clear all" (deletes read events), "Load more". Opening an event marks it read and
 *   goes to its page; the check button marks it read without leaving.
 * - Opening the panel never marks anything read on its own.
 *
 * Data comes from the shared notification store (live pings on the HR
 * stream, a 60-second fallback poll).
 */
export default function NotificationBell() {
  const { t } = useLanguage();
  const navigate = useNavigate();
  const { notify } = useToast();
  const { summary, loading, error } = useNotifications();

  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<Tab>("all");
  const [now, setNow] = useState(() => Date.now());
  const [older, setOlder] = useState<NotificationItem[]>([]);
  const [olderHasMore, setOlderHasMore] = useState<boolean | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadMoreFailed, setLoadMoreFailed] = useState(false);

  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const openRef = useLatestRef(open);

  const panelId = useId();
  const titleId = useId();
  const tabPanelId = useId();

  const unread = summary?.unread_count ?? 0;
  const badge = formatBadgeCount(unread);
  const items = useMemo(() => mergeItems(summary?.notifications ?? [], older), [summary, older]);
  const visible = tab === "unread" ? items.filter((item) => !item.is_read) : items;
  const hasMore = olderHasMore ?? summary?.has_more ?? false;

  // The bell rings whenever the unread count grows, never on a session's
  // first load. Each ring remounts the icon (new key), which restarts its CSS
  // animation; the count is tracked during render, as React recommends for
  // state derived from a previous value.
  const knownUnread = summary ? unread : null;
  const [previousUnread, setPreviousUnread] = useState<number | null>(knownUnread);
  const [ringKey, setRingKey] = useState(0);
  if (knownUnread !== previousUnread) {
    if (knownUnread !== null && previousUnread !== null && knownUnread > previousUnread) {
      setRingKey((key) => key + 1);
    }
    setPreviousUnread(knownUnread);
  }

  const close = useCallback((restoreFocus: boolean) => {
    setOpen(false);
    if (restoreFocus) triggerRef.current?.focus();
  }, []);

  // Opening shows fresh relative times and a fresh list from the top.
  const openPanel = useCallback(() => {
    setNow(Date.now());
    setOlder([]);
    setOlderHasMore(null);
    setLoadMoreFailed(false);
    setOpen(true);
    void refreshNotifications();
  }, []);

  const openItem = useCallback(
    (item: NotificationItem) => {
      if (!item.is_read) {
        setOlder((current) => current.map((row) => (row.id === item.id ? { ...row, is_read: true } : row)));
        void markNotificationAsRead(item.id);
      }
      const target = notificationTarget(item);
      if (target) {
        close(false);
        navigate(target);
      }
    },
    [close, navigate],
  );

  // Arrivals become pop-ups while the panel is closed (open, they are in view).
  useEffect(
    () =>
      subscribeNotificationArrivals((arrived) => {
        if (openRef.current) return;
        if (arrived.length > MAX_POPUPS) {
          notify({
            tone: "info",
            title: t("notificationCenter.popup.many", { count: arrived.length }),
            icon: <Bell size={18} />,
            action: { label: t("notificationCenter.popup.open"), onClick: openPanel },
          });
          return;
        }
        // Oldest first, so the newest ends up on top of the stack.
        for (const item of [...arrived].reverse()) {
          const { title, body } = notificationText(item, Date.now(), t);
          const target = notificationTarget(item);
          const Icon = ICONS[item.type];
          notify({
            tone: TOAST_TONES[notificationTone(item.type)],
            title,
            message: body,
            icon: <Icon size={18} />,
            action: target
              ? { label: t("notificationCenter.popup.view"), onClick: () => openItem(item) }
              : undefined,
          });
        }
      }),
    [notify, openItem, openPanel, openRef, t],
  );

  // Focus moves into the panel when it opens.
  useEffect(() => {
    if (open) panelRef.current?.focus();
  }, [open]);

  // Escape closes (focus back on the bell); a click outside closes.
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.stopPropagation();
        close(true);
      }
    };
    const onPointerDown = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) close(false);
    };
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("mousedown", onPointerDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("mousedown", onPointerDown);
    };
  }, [open, close]);

  // Relative times stay right while the panel is open.
  useEffect(() => {
    if (!open) return;
    const timer = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(timer);
  }, [open]);

  function markOne(item: NotificationItem) {
    setOlder((current) => current.map((row) => (row.id === item.id ? { ...row, is_read: true } : row)));
    void markNotificationAsRead(item.id);
  }

  function markAll() {
    const newest = items[0];
    if (!newest) return;
    setOlder((current) => current.map((row) => ({ ...row, is_read: true })));
    void markAllNotificationsAsRead(newest.id);
  }

  function clearRead() {
    setOlder((current) => current.filter((row) => !row.is_read));
    void clearReadNotifications();
  }

  async function loadMore() {
    const oldest = items[items.length - 1];
    if (!oldest || loadingMore) return;
    setLoadingMore(true);
    setLoadMoreFailed(false);
    try {
      const page = await fetchNotificationPage(oldest.id);
      setOlder((current) => [...current, ...page.notifications]);
      setOlderHasMore(page.has_more);
    } catch {
      setLoadMoreFailed(true);
    } finally {
      setLoadingMore(false);
    }
  }

  const label = unread > 0 ? t("notificationCenter.bellUnread", { count: unread }) : t("notificationCenter.bell");

  let content: ReactNode;
  if (!summary && loading) {
    content = (
      <div className="notification-skeleton" aria-busy="true" aria-label={t("notificationCenter.loading")}>
        {[0, 1, 2].map((key) => (
          <div key={key} className="notification-skeleton-row">
            <span className="notification-skeleton-icon" />
            <span className="notification-skeleton-lines">
              <span />
              <span />
            </span>
          </div>
        ))}
      </div>
    );
  } else if (!summary && error) {
    content = (
      <div className="notification-empty" role="alert">
        <span className="notification-empty-icon notification-empty-icon--error" aria-hidden="true">
          <AlertTriangle size={22} />
        </span>
        <p className="notification-empty-title">{t("notificationCenter.loadError")}</p>
        <button type="button" className="notification-link-button" onClick={() => void refreshNotifications()}>
          {t("notificationCenter.retry")}
        </button>
      </div>
    );
  } else if (visible.length === 0) {
    const unreadTab = tab === "unread" && items.length > 0;
    content = (
      <div className="notification-empty">
        <span className="notification-empty-icon" aria-hidden="true">
          {unreadTab ? <CheckCheck size={22} /> : <Inbox size={22} />}
        </span>
        <p className="notification-empty-title">
          {t(unreadTab ? "notificationCenter.emptyUnread" : "notificationCenter.empty")}
        </p>
        <p className="notification-empty-hint">
          {t(unreadTab ? "notificationCenter.emptyUnreadHint" : "notificationCenter.emptyHint")}
        </p>
      </div>
    );
  } else {
    const groups = new Map<DayGroup, NotificationItem[]>();
    for (const item of visible) {
      const group = dayGroup(item.created_at, now);
      groups.set(group, [...(groups.get(group) ?? []), item]);
    }
    content = (
      <>
        {GROUP_ORDER.filter((group) => groups.has(group)).map((group) => (
          <section key={group} className="notification-group" aria-label={t(`notificationCenter.groups.${group}`)}>
            <h3 className="notification-group-label">{t(`notificationCenter.groups.${group}`)}</h3>
            <ul className="notification-list">
              {groups.get(group)!.map((item) => {
                const { title, body } = notificationText(item, now, t);
                const isUnread = !item.is_read;
                return (
                  <li
                    key={item.id}
                    className={`notification-row${isUnread ? " notification-row--unread" : ""}`}
                    data-type={item.type}
                  >
                    <button type="button" className="notification-row-main" onClick={() => openItem(item)}>
                      <NotificationIcon type={item.type} />
                      <span className="notification-row-text">
                        <span className="notification-row-title">
                          {title}
                          {isUnread && <span className="sr-only">, {t("notificationCenter.unread")}</span>}
                        </span>
                        <span className="notification-row-body">{body}</span>
                        <span className="notification-row-meta">
                          <time dateTime={item.created_at}>{relativeTime(item.created_at, now, t)}</time>
                          {item.actor_name && (
                            <span className="notification-row-actor">
                              {t("notificationCenter.byActor", { name: item.actor_name })}
                            </span>
                          )}
                        </span>
                      </span>
                      {isUnread && <span className="notification-row-dot" aria-hidden="true" />}
                    </button>
                    {isUnread && (
                      <button
                        type="button"
                        className="notification-row-read"
                        onClick={() => markOne(item)}
                        aria-label={t("notificationCenter.markRead")}
                        title={t("notificationCenter.markRead")}
                      >
                        <Check size={14} aria-hidden="true" />
                      </button>
                    )}
                  </li>
                );
              })}
            </ul>
          </section>
        ))}
        {tab === "all" && (hasMore || loadMoreFailed) && (
          <div className="notification-more">
            {loadMoreFailed && <p className="notification-more-error">{t("notificationCenter.loadMoreError")}</p>}
            <button
              type="button"
              className="notification-link-button"
              onClick={() => void loadMore()}
              disabled={loadingMore}
            >
              {t(loadingMore ? "notificationCenter.loadingMore" : "notificationCenter.loadMore")}
            </button>
          </div>
        )}
      </>
    );
  }

  return (
    <div className="notification-bell" ref={rootRef}>
      <button
        ref={triggerRef}
        type="button"
        className={`header-icon-button header-bell${open ? " is-open" : ""}`}
        onClick={() => (open ? close(false) : openPanel())}
        aria-label={label}
        title={label}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
      >
        <Bell
          key={ringKey}
          size={18}
          aria-hidden="true"
          className={`header-bell-icon${ringKey > 0 ? " header-bell-icon--ring" : ""}`}
        />
        {badge && (
          <span className="header-bell-badge" aria-hidden="true" data-testid="notification-badge">
            {badge}
          </span>
        )}
      </button>

      {open && (
        <div
          ref={panelRef}
          id={panelId}
          className="notification-panel"
          role="dialog"
          aria-labelledby={titleId}
          tabIndex={-1}
        >
          <div className="notification-panel-header">
            <div className="notification-panel-heading">
              <h2 id={titleId} className="notification-panel-title">
                {t("notificationCenter.title")}
              </h2>
              {unread > 0 && (
                <span className="notification-panel-pill">{t("notificationCenter.newCount", { count: unread })}</span>
              )}
            </div>
            <div className="notification-panel-actions">
              <button
                type="button"
                className="notification-panel-action"
                onClick={markAll}
                disabled={unread === 0 || items.length === 0}
              >
                <CheckCheck size={15} aria-hidden="true" />
                <span>{t("notificationCenter.markAllRead")}</span>
              </button>
              <button
                type="button"
                className="notification-panel-action"
                onClick={clearRead}
                disabled={!items.some((item) => item.is_read)}
                title={t("notificationCenter.clearReadHint")}
              >
                <Trash2 size={15} aria-hidden="true" />
                <span>{t("notificationCenter.clearRead")}</span>
              </button>
            </div>
          </div>

          <div className="notification-tabs" role="tablist" aria-label={t("notificationCenter.title")}>
            {(["all", "unread"] as const).map((value) => (
              <button
                key={value}
                type="button"
                role="tab"
                className="notification-tab"
                aria-selected={tab === value}
                aria-controls={tabPanelId}
                onClick={() => setTab(value)}
              >
                {t(`notificationCenter.tabs.${value}`)}
                {value === "unread" && badge && <span className="notification-tab-count">{badge}</span>}
              </button>
            ))}
          </div>

          <div id={tabPanelId} className="notification-panel-body" role="tabpanel">
            {content}
          </div>
        </div>
      )}
    </div>
  );
}
