/**
 * Language controls.
 *
 * Two distinct concerns, deliberately not merged:
 *
 * - `InterfaceLanguageSelector` changes the language of the *application chrome*
 *   and persists that choice. It lives in the app shell.
 * - `AnalysisLanguageSelector` chooses the language of the *result* for one
 *   assessment, defaulting to "detect automatically". It lives on the assessment
 *   form.
 *
 * Both show endonyms, never language codes: a Tamil speaker looks for தமிழ், not
 * "ta". Automatic detection is the default everywhere, because the requirement is
 * that a user is never forced to classify their own language.
 */
import { LOCALE_ENDONYMS, UI_LOCALES, useI18n, type UiLocale } from '../lib/i18n';

/** Backend language values that a user may request for the result. */
export const ANALYSIS_LANGUAGES = [
  { value: 'english', endonym: 'English' },
  { value: 'hindi', endonym: 'हिन्दी' },
  { value: 'telugu', endonym: 'తెలుగు' },
  { value: 'kannada', endonym: 'ಕನ್ನಡ' },
  { value: 'malayalam', endonym: 'മലയാളം' },
  { value: 'tamil', endonym: 'தமிழ்' },
] as const;

export function InterfaceLanguageSelector({ className = '' }: { className?: string }) {
  const { locale, setLocale, t } = useI18n();
  return (
    <label className={`inline-flex items-center gap-2 text-sm ${className}`}>
      <span className="sr-only">{t('assessment.languageLabel')}</span>
      <select
        aria-label={t('assessment.languageLabel')}
        className="select w-auto px-2 py-1.5 text-sm"
        onChange={(event) => setLocale(event.target.value as UiLocale)}
        value={locale}
      >
        {UI_LOCALES.map((code) => (
          <option key={code} value={code}>
            {LOCALE_ENDONYMS[code]}
          </option>
        ))}
      </select>
    </label>
  );
}

interface AnalysisLanguageSelectorProps {
  /** `null` means automatic detection. */
  value: string | null;
  onChange: (value: string | null) => void;
  disabled?: boolean;
  /** Set after a low-confidence detection, to draw attention to the control. */
  highlight?: boolean;
}

export function AnalysisLanguageSelector({
  value,
  onChange,
  disabled = false,
  highlight = false,
}: AnalysisLanguageSelectorProps) {
  const { t } = useI18n();
  return (
    <div className="space-y-1">
      <label
        className="block text-sm font-medium text-ink-soft"
        htmlFor="analysis-language"
      >
        {t('assessment.languageLabel')}
      </label>
      <select
        aria-describedby="analysis-language-help"
        className={`select sm:w-auto ${
          highlight ? 'border-warn-line ring-2 ring-warn-line' : ''
        }`}
        disabled={disabled}
        id="analysis-language"
        onChange={(event) => onChange(event.target.value === 'auto' ? null : event.target.value)}
        value={value ?? 'auto'}
      >
        <option value="auto">{t('assessment.languageAuto')}</option>
        {ANALYSIS_LANGUAGES.map((language) => (
          <option key={language.value} value={language.value}>
            {language.endonym}
          </option>
        ))}
      </select>
      <p className="text-xs text-muted" id="analysis-language-help">
        {t('assessment.languageHelp')}
      </p>
    </div>
  );
}
