import { useCallback, useRef, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { Bell, CalendarClock, FileText, Sparkles, type LucideIcon } from "lucide-react";
import Dropdown, { DropdownLabel } from "../ui/Dropdown";
import { useLanguage } from "../../contexts/LanguageContext";
import { openNotifications, useNotifications } from "../../hooks/useNotifications";
import { formatBadgeCount, notificationTarget } from "../../services/notificationsService";
import { notificationText, relativeTime } from "../../utils/notificationText";
import type { NotificationItem, NotificationType } from "../../types/notification";

const ICONS: Record<NotificationType, LucideIcon> = {
  new_application: FileText,
  ai_analysis_completed: Sparkles,
  interview_upcoming: CalendarClock,
};

/**
 * Header bell: the unread count, and on click the recent events (new
 * applications, finished AI analyses, interviews in the next 24 hours), each
 * opening its page in the CRM.
 *
 * Data comes from the shared notification store (one 60-second refresh for
 * the bell and the sidebar badges). Opening loads the latest events and then
 * marks exactly those as read; the badge only clears once the server has
 * recorded that. Rows keep their "new" highlight while the panel stays open.
 */
export default function NotificationBell() {
  const { t } = useLanguage();
  const navigate = useNavigate();
  const { summary, loading, error } = useNotifications();
  // The list as it was when this opening loaded it (with its unread flags);
  // null while closed or before the first load of this opening finished.
  const [shown, setShown] = useState<NotificationItem[] | null>(null);
  const [now, setNow] = useState(0);
  // Each open/close gets a number, so a load that finishes after the panel
  // closed (or reopened) cannot touch the newer state.
  const openingRef = useRef(0);

  const handleOpenChange = useCallback((open: boolean) => {
    openingRef.current += 1;
    const opening = openingRef.current;
    if (!open) {
      setShown(null);
      return;
    }
    setNow(Date.now());
    void openNotifications((loaded) => {
      if (opening !== openingRef.current) return;
      setShown(loaded.notifications);
      setNow(Date.now());
    });
  }, []);

  const unread = summary?.unread_count ?? 0;
  const badge = formatBadgeCount(unread);
  const label =
    unread > 0 ? t("notificationCenter.bellUnread", { count: unread }) : t("notificationCenter.bell");
  const items = shown ?? summary?.notifications ?? [];

  let content: ReactNode;
  if (!summary && loading) {
    content = <p className="notification-menu-state">{t("notificationCenter.loading")}</p>;
  } else if (!summary && error) {
    content = (
      <p className="notification-menu-state" role="alert">
        {t("notificationCenter.loadError")}
      </p>
    );
  } else if (items.length === 0) {
    content = (
      <div className="notification-menu-state">
        <p className="notification-menu-empty">{t("notificationCenter.empty")}</p>
        <p>{t("notificationCenter.emptyHint")}</p>
      </div>
    );
  } else {
    content = items.map((item) => {
      const Icon = ICONS[item.type];
      const { title, body } = notificationText(item, now, t);
      const isUnread = !item.is_read;
      return (
        <button
          key={item.id}
          type="button"
          role="menuitem"
          tabIndex={-1}
          className={`notification-item${isUnread ? " notification-item--unread" : ""}`}
          data-type={item.type}
          onClick={() => navigate(notificationTarget(item))}
        >
          <span className={`notification-item-icon notification-item-icon--${item.type}`} aria-hidden="true">
            <Icon size={16} />
          </span>
          <span className="notification-item-text">
            <span className="notification-item-title">{title}</span>
            <span className="notification-item-body">{body}</span>
            <span className="notification-item-time">{relativeTime(item.occurred_at, now, t)}</span>
          </span>
          {isUnread && (
            <span className="notification-item-dot">
              <span className="sr-only">{t("notificationCenter.unread")}</span>
            </span>
          )}
        </button>
      );
    });
  }

  return (
    <Dropdown
      onOpenChange={handleOpenChange}
      menuClassName="notification-menu"
      trigger={({ toggle }) => (
        <button
          type="button"
          className="header-icon-button header-bell"
          onClick={toggle}
          aria-label={label}
          title={label}
        >
          <Bell size={18} aria-hidden="true" />
          {badge && (
            <span className="header-bell-badge" aria-hidden="true" data-testid="notification-badge">
              {badge}
            </span>
          )}
        </button>
      )}
    >
      <DropdownLabel>{t("notificationCenter.title")}</DropdownLabel>
      {content}
    </Dropdown>
  );
}
