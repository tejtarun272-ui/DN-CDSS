/**
 * Patient / Researcher switch.
 *
 * A two-option segmented control rather than a checkbox, because neither mode is
 * "on" or "off" - they are peers, and a checkbox labelled "researcher mode" would
 * imply patient mode is the absence of something.
 *
 * `aria-pressed` on each option, with a `group` wrapper carrying the label, so a
 * screen reader announces both the choice and which one is active. The full words
 * are shown from `sm` up and abbreviated below, since the header is tight on a
 * phone but the distinction still needs to be legible.
 */

import { useI18n } from '@/lib/i18n';
import { useViewMode, type ViewMode } from '@/lib/viewMode';

const OPTIONS: Array<{ value: ViewMode; labelKey: string; shortKey: string }> = [
  { value: 'patient', labelKey: 'viewMode.patient', shortKey: 'viewMode.patientShort' },
  { value: 'researcher', labelKey: 'viewMode.researcher', shortKey: 'viewMode.researcherShort' },
];

export function ViewModeToggle({ className = '' }: { className?: string }) {
  const { mode, setMode } = useViewMode();
  const { t } = useI18n();

  return (
    <div
      aria-label={t('viewMode.label')}
      className={`inline-flex rounded-lg border border-line bg-subtle p-0.5 ${className}`}
      role="group"
    >
      {OPTIONS.map((option) => {
        const isActive = mode === option.value;
        return (
          <button
            aria-pressed={isActive}
            className={`rounded-md px-2.5 py-1.5 text-xs font-semibold transition-colors ${
              isActive ? 'bg-surface text-accent-ink shadow-sm' : 'text-muted hover:text-ink'
            }`}
            key={option.value}
            onClick={() => setMode(option.value)}
            title={t(option.labelKey)}
            type="button"
          >
            <span className="hidden sm:inline">{t(option.labelKey)}</span>
            <span className="sm:hidden">{t(option.shortKey)}</span>
          </button>
        );
      })}
    </div>
  );
}
