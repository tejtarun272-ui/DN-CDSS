/**
 * Formatting helper tests.
 *
 * These are pure functions, so they are cheap to test exhaustively - and they are
 * worth testing because a duration rendered wrongly ("3 days" for a 3-month
 * history) would misrepresent a clinical finding.
 */

import { describe, expect, it } from 'vitest';

import {
  evidenceStrengthClasses,
  formatDuration,
  formatMs,
  formatNumber,
  formatParameters,
  formatPercent,
  hasDevanagari,
  humaniseEntityType,
  humaniseKey,
  languageLabel,
} from './format';

describe('formatDuration', () => {
  it('renders the unit that matches the magnitude', () => {
    expect(formatDuration(0.5)).toBe('less than a day');
    expect(formatDuration(1)).toBe('1 day');
    expect(formatDuration(5)).toBe('5 days');
    expect(formatDuration(21)).toBe('3 weeks');
    expect(formatDuration(91.31)).toBe('3 months');
    expect(formatDuration(182.62)).toBe('6 months');
    expect(formatDuration(365.25)).toBe('1 year');
    expect(formatDuration(1826.25)).toBe('5 years');
  });

  it('handles missing values without inventing one', () => {
    expect(formatDuration(null)).toBe('\u2014');
    expect(formatDuration(undefined)).toBe('\u2014');
    expect(formatDuration(Number.NaN)).toBe('\u2014');
  });
});

describe('formatMs', () => {
  it('switches to seconds above a thousand milliseconds', () => {
    expect(formatMs(0.4)).toBe('<1 ms');
    expect(formatMs(250)).toBe('250 ms');
    expect(formatMs(1500)).toBe('1.50 s');
    expect(formatMs(12_000)).toBe('12.0 s');
    expect(formatMs(null)).toBe('\u2014');
  });
});

describe('formatPercent / formatNumber / formatParameters', () => {
  it('formats known values and refuses unknown ones', () => {
    expect(formatPercent(0.1234, 1)).toBe('12.3%');
    expect(formatPercent(null)).toBe('\u2014');
    expect(formatNumber(1234)).toBe('1,234');
    expect(formatNumber(null)).toBe('\u2014');
    expect(formatParameters(117_700_000)).toBe('117.7M');
    expect(formatParameters(237_600_000)).toBe('237.6M');
    expect(formatParameters(0)).toBe('\u2014');
  });
});

describe('humaniseKey / humaniseEntityType', () => {
  it('strips the namespace and title-cases the remainder', () => {
    expect(humaniseKey('symptom.burning')).toBe('Burning');
    expect(humaniseKey('temporal_pattern.nocturnal')).toBe('Nocturnal');
    expect(humaniseKey('insufficient_information')).toBe('Insufficient information');
    expect(humaniseKey(null)).toBe('\u2014');
    expect(humaniseEntityType('BODY_LOCATION')).toBe('Body location');
  });
});

describe('hasDevanagari', () => {
  it('detects Devanagari so the Hindi font can be applied', () => {
    expect(hasDevanagari('मेरे पैरों में जलन है')).toBe(true);
    expect(hasDevanagari('mere pairon mein jalan hai')).toBe(false);
    expect(hasDevanagari('mixed मेरे text')).toBe(true);
    expect(hasDevanagari('')).toBe(false);
  });
});

describe('languageLabel', () => {
  it('maps API codes to display labels', () => {
    expect(languageLabel('hindi')).toBe('Hindi');
    expect(languageLabel('hinglish')).toBe('Hinglish');
    expect(languageLabel('mixed')).toBe('Code-mixed');
    expect(languageLabel('unknown')).toBe('Unknown');
  });
});

describe('evidenceStrengthClasses', () => {
  it('uses one hue progression and never a red alert colour', () => {
    const bands = ['insufficient_information', 'limited', 'moderate', 'substantial', 'extensive'];
    for (const band of bands) {
      const classes = evidenceStrengthClasses(band);
      expect(classes.length).toBeGreaterThan(0);
      // Red is reserved for genuine red flags, not for score bands.
      expect(classes).not.toMatch(/\bbg-(red|alert)/);
    }
    expect(evidenceStrengthClasses(undefined)).toContain('slate');
  });
});
