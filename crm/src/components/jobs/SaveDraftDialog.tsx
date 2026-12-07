import { FileText } from "lucide-react";
import Button from "../ui/Button";
import Modal from "../ui/Modal";
import { useLanguage } from "../../contexts/LanguageContext";

type SaveDraftDialogProps = {
  open: boolean;
  /** True while the draft is being saved: every choice waits for it. */
  saving: boolean;
  /** The flow was resumed from a saved draft (wording: "unsaved changes"). */
  existingDraft: boolean;
  onSaveDraft: () => void;
  onDiscard: () => void;
  onStay: () => void;
};

/**
 * Asked when HR leaves the create-job flow half way: keep the unfinished
 * job as a draft on the Jobs page, leave without saving, or stay. Escape,
 * the close button and the backdrop all mean "stay", so nothing is lost by
 * accident.
 */
export default function SaveDraftDialog({
  open,
  saving,
  existingDraft,
  onSaveDraft,
  onDiscard,
  onStay,
}: SaveDraftDialogProps) {
  const { t } = useLanguage();
  return (
    <Modal
      open={open}
      title={t("jobs.drafts.leaveTitle")}
      onClose={onStay}
      size="sm"
      busy={saving}
      footer={
        <div className="save-draft-actions">
          <Button variant="secondary" onClick={onStay} disabled={saving}>
            {t("jobs.drafts.stay")}
          </Button>
          <Button variant="danger" onClick={onDiscard} disabled={saving}>
            {t("jobs.drafts.leaveWithoutSaving")}
          </Button>
          <Button onClick={onSaveDraft} loading={saving} disabled={saving}>
            {saving ? t("jobs.drafts.savingDraft") : t("jobs.drafts.saveAsDraft")}
          </Button>
        </div>
      }
    >
      <div className="confirm-danger">
        <span className="confirm-draft-icon" aria-hidden="true">
          <FileText size={18} />
        </span>
        <p className="modal-message">
          {t(existingDraft ? "jobs.drafts.leaveMessageExisting" : "jobs.drafts.leaveMessage")}
        </p>
      </div>
    </Modal>
  );
}
