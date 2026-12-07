import { useEffect, useRef } from "react";
import { WifiOff } from "lucide-react";
import { useOnlineStatus } from "../../hooks/useOnlineStatus";
import { useLanguage } from "../../contexts/LanguageContext";
import { useNotify } from "../../contexts/ToastContext";

/**
 * Tells the user when the connection drops, instead of letting every action
 * fail with a generic error: a banner stays up while offline, and a short
 * "back online" toast confirms the recovery. Mounted once, beside <Toaster />.
 */
export default function NetworkStatus() {
  const online = useOnlineStatus();
  const { t } = useLanguage();
  const notify = useNotify();
  const wasOffline = useRef(!online);

  useEffect(() => {
    if (!online) {
      wasOffline.current = true;
      return;
    }
    if (wasOffline.current) {
      wasOffline.current = false;
      notify.success(t("network.backOnline"));
    }
  }, [online, notify, t]);

  if (online) return null;

  return (
    <div className="network-banner" role="status" aria-live="polite">
      <WifiOff size={16} aria-hidden="true" />
      <span className="network-banner-text">
        <strong>{t("network.offlineTitle")}</strong> {t("network.offlineMessage")}
      </span>
    </div>
  );
}
