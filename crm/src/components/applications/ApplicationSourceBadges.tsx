import type { ReactNode } from "react";
import { BellOff, FileUp, Mail, MailCheck, MailWarning, MailX, UserX } from "lucide-react";
import Badge, { type BadgeTone } from "../ui/Badge";
import { useLanguage } from "../../contexts/LanguageContext";
import type { Candidate, CandidateNotificationStatus } from "../../types/candidate";

type Props = Pick<Candidate, "source" | "candidate_notified_at" | "candidate_notification">;

const ICON_SIZE = 12;

/** Tone and icon of each email status (labels come from the catalog). */
const STATUS_LOOK: Record<CandidateNotificationStatus, { tone: BadgeTone; icon: ReactNode }> = {
  queued: { tone: "neutral", icon: <Mail size={ICON_SIZE} aria-hidden="true" /> },
  sending: { tone: "neutral", icon: <Mail size={ICON_SIZE} aria-hidden="true" /> },
  sent: { tone: "info", icon: <Mail size={ICON_SIZE} aria-hidden="true" /> },
  delivered: { tone: "success", icon: <MailCheck size={ICON_SIZE} aria-hidden="true" /> },
  bounced: { tone: "danger", icon: <MailX size={ICON_SIZE} aria-hidden="true" /> },
  complained: { tone: "danger", icon: <MailX size={ICON_SIZE} aria-hidden="true" /> },
  failed: { tone: "danger", icon: <MailWarning size={ICON_SIZE} aria-hidden="true" /> },
  skipped: { tone: "warning", icon: <MailWarning size={ICON_SIZE} aria-hidden="true" /> },
  not_me: { tone: "danger", icon: <UserX size={ICON_SIZE} aria-hidden="true" /> },
  opted_out: { tone: "neutral", icon: <BellOff size={ICON_SIZE} aria-hidden="true" /> },
};

/** Skip/failure reasons the catalog explains; anything else gets the generic text. */
const KNOWN_REASONS = new Set(["suppressed", "bad_email", "daily_limit", "duplicate", "email_not_configured"]);

/**
 * Marks an application HR created from an uploaded CV and what happened to
 * the email that tells the candidate about it. Nothing for form applications.
 */
export default function ApplicationSourceBadges({ source, candidate_notified_at, candidate_notification }: Props) {
  const { t } = useLanguage();
  if (source !== "hr_upload") return null;

  let emailBadge: ReactNode = null;
  if (candidate_notification) {
    const { status, reason } = candidate_notification;
    const look = STATUS_LOOK[status] ?? STATUS_LOOK.failed;
    const reasonKey = reason && KNOWN_REASONS.has(reason) ? reason : "other";
    const title =
      status === "skipped" || status === "failed"
        ? t(`applications.notification.reason.${reasonKey}`)
        : t(`applications.notification.title.${status}`);
    emailBadge = (
      <Badge tone={look.tone} icon={look.icon} title={title}>
        {t(`applications.notification.status.${status}`)}
      </Badge>
    );
  } else if (!candidate_notified_at) {
    emailBadge = (
      <Badge
        tone="warning"
        icon={<BellOff size={ICON_SIZE} aria-hidden="true" />}
        title={t("applications.source.notNotifiedTitle")}
      >
        {t("applications.source.notNotified")}
      </Badge>
    );
  }

  return (
    <>
      <Badge tone="neutral" icon={<FileUp size={ICON_SIZE} aria-hidden="true" />}>
        {t("applications.source.hrUpload")}
      </Badge>
      {emailBadge}
    </>
  );
}

