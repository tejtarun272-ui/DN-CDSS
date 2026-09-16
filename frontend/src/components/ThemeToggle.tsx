/**
 * Theme control: a two-state toggle plus a way back to following the system.
 *
 * Why the sun and moon share one box
 * ----------------------------------
 * Both icons are always rendered and cross-fade past each other, rather than one
 * being swapped for the other. Swapping remounts the SVG, which kills the
 * transition and makes the control feel like a page reload. Rotating and fading
 * two stacked icons keeps it on the compositor.
 *
 * Accessibility
 * -------------
 * This is a real `<button>` with `aria-pressed`, so a screen reader announces the
 * state rather than just "button". The label says what pressing it will *do*, not
 * what the current theme is, which is the convention users expect from a toggle.
 * `title` carries the same text for pointer users.
 *
 * "System" is reachable, not buried
 * ---------------------------------
 * The preference is a tri-state (see `lib/theme`), but a three-way control in the
 * header would be noise. The toggle flips light/dark; a small adjacent button
 * appears *only* once the user has overridden the system, offering the way back.
 * That keeps the common action one click and the rare action discoverable.
 */

import { useI18n } from '@/lib/i18n';
import { useTheme } from '@/lib/theme';

export function ThemeToggle({ className = '' }: { className?: string }) {
  const { theme, preference, toggle, setPreference } = useTheme();
  const { t } = useI18n();
  const isDark = theme === 'dark';
  const label = isDark ? t('theme.switchToLight') : t('theme.switchToDark');

  return (
    <div className={`flex items-center gap-1 ${className}`}>
      <button
        type="button"
        onClick={toggle}
        aria-pressed={isDark}
        aria-label={label}
        title={label}
        className="group relative grid h-9 w-9 place-items-center rounded-lg border border-line
                   bg-surface text-muted transition-colors hover:border-line-strong
                   hover:bg-subtle hover:text-ink"
      >
        {/* Both icons are stacked; only their opacity and rotation change. */}
        <span className="relative block h-[18px] w-[18px]">
          <svg
            aria-hidden="true"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            className={`absolute inset-0 transition-all duration-300 ${
              isDark ? 'rotate-90 scale-50 opacity-0' : 'rotate-0 scale-100 opacity-100'
            }`}
          >
            <circle cx="12" cy="12" r="4.2" />
            <path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.1 5.1l1.4 1.4M17.5 17.5l1.4 1.4M18.9 5.1l-1.4 1.4M6.5 17.5l-1.4 1.4" />
          </svg>
          <svg
            aria-hidden="true"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
            className={`absolute inset-0 transition-all duration-300 ${
              isDark ? 'rotate-0 scale-100 opacity-100' : '-rotate-90 scale-50 opacity-0'
            }`}
          >
            <path d="M20.5 14.6A8.5 8.5 0 1 1 9.4 3.5a7 7 0 0 0 11.1 11.1Z" />
          </svg>
        </span>
      </button>

      {/*
        Only offered once the user has taken manual control - there is nothing to
        return to otherwise, and an always-visible third control would clutter the
        header for everyone who never touches it.
      */}
      {preference !== 'system' ? (
        <button
          type="button"
          onClick={() => setPreference('system')}
          aria-label={t('theme.useSystem')}
          title={t('theme.useSystem')}
          className="hidden h-9 items-center rounded-lg px-2 text-[11px] font-semibold uppercase
                     tracking-wide text-faint transition-colors hover:bg-subtle hover:text-ink
                     sm:inline-flex"
        >
          {t('theme.auto')}
        </button>
      ) : null}
    </div>
  );
}
