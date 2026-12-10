import { ChevronDown } from "lucide-react";
import Menu from "./Menu";
import LanguageFlag, { type FlagId } from "./LanguageFlag";
import { LANGUAGES, useI18n, type Language } from "../../i18n";

const FLAGS: Record<Language, FlagId> = { uz: "uz", kiril: "uz", ru: "ru", en: "gb" };

/**
 * Interface language selector, styled like the CRM's: `[flag] UZ ⌄` in the
 * bar, flag and native name for each option. Each language has its own URL,
 * so choosing one navigates to the same page in that language (and remembers
 * the choice).
 */
export default function LanguageMenu({ align }: { align?: "start" | "end" }) {
  const { language, setLanguage, t } = useI18n();
  const current = LANGUAGES.find((item) => item.code === language) ?? LANGUAGES[0];

  return (
    <Menu<Language>
      // Contains the visible code too, so "click UZ" works for voice control.
      label={`${t.nav.language}: ${current.label} (${current.short})`}
      align={align}
      triggerClassName="language-selector-trigger"
      trigger={
        <>
          <LanguageFlag flag={FLAGS[current.code]} />
          <span className="language-selector-code" aria-hidden="true">
            {current.short}
          </span>
          <ChevronDown size={14} className="language-selector-caret" aria-hidden="true" />
        </>
      }
      value={language}
      onChange={setLanguage}
      options={LANGUAGES.map((item) => ({
        value: item.code,
        label: item.label,
        icon: <LanguageFlag flag={FLAGS[item.code]} />,
      }))}
    />
  );
}
