import { useEffect } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { getMiniApp } from "./miniApp";

/**
 * Drives Telegram's own back button (in the Mini App header) from the app's
 * history: shown once there is a page to go back to, hidden on the first
 * page, where Telegram shows "Close" instead. Renders nothing; outside
 * Telegram it does nothing at all.
 */
export default function TelegramBackButton() {
  const location = useLocation();
  const navigate = useNavigate();

  useEffect(() => {
    const miniApp = getMiniApp();
    if (!miniApp || !miniApp.isVersionAtLeast("6.1")) return;
    // React Router numbers its history entries; 0 is where the app opened.
    const index = (window.history.state as { idx?: number } | null)?.idx ?? 0;
    if (index <= 0) {
      miniApp.BackButton.hide();
      return;
    }
    const goBack = () => navigate(-1);
    miniApp.BackButton.onClick(goBack);
    miniApp.BackButton.show();
    return () => miniApp.BackButton.offClick(goBack);
  }, [location.key, navigate]);

  return null;
}
