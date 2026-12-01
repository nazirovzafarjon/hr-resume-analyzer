import { ChevronDown } from "lucide-react";
import Dropdown, { DropdownItem, DropdownLabel } from "./Dropdown";
import LanguageFlag from "./LanguageFlag";
import { useLanguage } from "../../contexts/LanguageContext";
import { LANGUAGE_META, LANGUAGE_ORDER } from "../../contexts/languages";

/**
 * Interface language selector: `[flag] UZ ⌄` in the bar, flag and native name
 * for each option in the menu. Switching re-renders the whole UI immediately
 * (no reload) and the language provider remembers the choice.
 */
export default function LanguageSelector() {
  const { language, setLanguage, t } = useLanguage();
  const current = LANGUAGE_META[language];
  // Contains the visible code too, so "click UZ" works for voice control.
  const label = `${t("shell.selectLanguage")}: ${current.nativeName} (${current.shortCode})`;

  return (
    <Dropdown
      trigger={({ toggle }) => (
        <button
          type="button"
          className="language-selector-trigger"
          onClick={toggle}
          aria-label={label}
          title={label}
        >
          <LanguageFlag flag={current.flag} />
          <span className="language-selector-code">{current.shortCode}</span>
          <ChevronDown size={14} className="language-selector-caret" aria-hidden="true" />
        </button>
      )}
    >
      <DropdownLabel>{t("palette.groupLanguage")}</DropdownLabel>
      {LANGUAGE_ORDER.map((code) => {
        const meta = LANGUAGE_META[code];
        return (
          <DropdownItem
            key={code}
            role="menuitemradio"
            checked={language === code}
            icon={<LanguageFlag flag={meta.flag} />}
            onClick={() => setLanguage(code)}
          >
            {/* Each name is in its own language: tell screen readers so. */}
            <span lang={meta.htmlLang}>{meta.nativeName}</span>
          </DropdownItem>
        );
      })}
    </Dropdown>
  );
}
