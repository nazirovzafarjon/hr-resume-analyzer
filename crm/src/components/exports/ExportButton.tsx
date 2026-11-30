/**
 * ExportButton - Trigger button for opening the export modal
 */

import { Download } from "lucide-react";
import Button from "../ui/Button";
import { useLanguage } from "../../contexts/LanguageContext";

interface ExportButtonProps {
  onClick: () => void;
  disabled?: boolean;
}

export function ExportButton({ onClick, disabled }: ExportButtonProps) {
  const { t } = useLanguage();
  return (
    <Button
      variant="secondary"
      icon={<Download size={16} />}
      onClick={onClick}
      disabled={disabled}
    >
      {t("common.exportTable")}
    </Button>
  );
}
