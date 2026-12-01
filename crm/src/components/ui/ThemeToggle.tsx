import { Moon, Sun } from "lucide-react";
import { useTheme } from "../../contexts/ThemeContext";
import { useLanguage } from "../../contexts/LanguageContext";

/**
 * One-click Light ⇄ Dark switch.
 *
 * The icon shows the theme on screen now (`resolvedTheme`), not the stored
 * preference: with "System" on a dark OS it is the moon. A click always
 * stores an explicit light or dark choice; "System" stays available in
 * Settings → Appearance and in the command palette.
 *
 * The accessible name says what a press will do ("Switch to light theme"),
 * which also tells the current state. There is deliberately no aria-pressed:
 * a label that changes with the state and a pressed state would contradict
 * each other.
 */
export default function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme();
  const { t } = useLanguage();

  const isDark = resolvedTheme === "dark";
  const label = t(isDark ? "appearance.switchToLight" : "appearance.switchToDark");
  const Icon = isDark ? Moon : Sun;

  return (
    <button
      type="button"
      className="header-icon-button theme-toggle"
      onClick={() => setTheme(isDark ? "light" : "dark")}
      aria-label={label}
      title={label}
    >
      <Icon size={18} aria-hidden="true" />
    </button>
  );
}
