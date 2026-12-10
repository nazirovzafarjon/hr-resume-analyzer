import { Moon, Sun } from "lucide-react";
import { useTheme } from "../../lib/theme";
import { useI18n } from "../../i18n";

/**
 * One-click Light ⇄ Dark switch, the same control as the CRM header
 * (crm/src/components/ui/ThemeToggle.tsx).
 *
 * The icon shows the theme on screen now (`resolvedTheme`), not the stored
 * preference: with "System" on a dark OS it is the moon. A click stores an
 * explicit light or dark choice; "System" stays the default until then.
 *
 * The accessible name says what a press will do ("Switch to light theme"),
 * which also tells the current state, so there is no aria-pressed.
 */
export default function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme();
  const { t } = useI18n();

  const isDark = resolvedTheme === "dark";
  const label = isDark ? t.nav.switchToLight : t.nav.switchToDark;
  const Icon = isDark ? Moon : Sun;

  return (
    <button
      type="button"
      className="icon-button theme-toggle"
      onClick={() => setTheme(isDark ? "light" : "dark")}
      aria-label={label}
      title={label}
    >
      <Icon size={18} aria-hidden="true" />
    </button>
  );
}
