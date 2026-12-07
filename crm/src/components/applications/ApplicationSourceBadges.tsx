import { BellOff, FileUp } from "lucide-react";
import Badge from "../ui/Badge";
import { useLanguage } from "../../contexts/LanguageContext";
import type { Candidate } from "../../types/candidate";

type Props = Pick<Candidate, "source" | "candidate_notified_at">;

/**
 * Marks an application HR created from an uploaded CV, and whether the
 * candidate was told about it. Renders nothing for form applications.
 */
export default function ApplicationSourceBadges({ source, candidate_notified_at }: Props) {
  const { t } = useLanguage();
  if (source !== "hr_upload") return null;
  return (
    <>
      <Badge tone="neutral" icon={<FileUp size={12} aria-hidden="true" />}>
        {t("applications.source.hrUpload")}
      </Badge>
      {!candidate_notified_at && (
        <Badge
          tone="warning"
          icon={<BellOff size={12} aria-hidden="true" />}
          title={t("applications.source.notNotifiedTitle")}
        >
          {t("applications.source.notNotified")}
        </Badge>
      )}
    </>
  );
}
