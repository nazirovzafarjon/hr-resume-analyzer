import { useLanguage } from "../../contexts/LanguageContext";
import type { CandidateUpdateInfo } from "../../types/candidate";
import { formatDateTime } from "../../utils/date";

const ON_ITS_WAY = new Set(["queued", "sending", "sent", "delivered"]);

/**
 * Tells HR that a change reaches the candidate by email, and until when it
 * can still be taken back. Nothing when no such email exists.
 */
export default function CandidateUpdateNote({ update }: { update?: CandidateUpdateInfo | null }) {
  const { t } = useLanguage();
  if (!update) return null;

  let text: string;
  if (update.status === "scheduled" && update.send_after) {
    text = t("applications.updateEmail.scheduled", { time: formatDateTime(update.send_after) });
  } else if (update.sent_at && ON_ITS_WAY.has(update.status)) {
    text = t("applications.updateEmail.sent", { time: formatDateTime(update.sent_at) });
  } else if (ON_ITS_WAY.has(update.status)) {
    text = t("applications.updateEmail.sending");
  } else {
    text = t("applications.updateEmail.notSent");
  }
  return (
    <p className="field-hint" role="status">
      {text}
    </p>
  );
}
