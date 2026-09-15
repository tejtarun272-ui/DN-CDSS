/**
 * Renders the submitted text with each extracted mention highlighted in place.
 *
 * This component is the clearest evidence a user has that the system read *their*
 * words: the highlight offsets come from `entity.char_start` / `char_end`, which
 * the backend computed against the original input (the normaliser tracks a
 * character-level offset map precisely so this stays correct even after Unicode
 * clean-up).
 *
 * Overlaps are resolved by preferring the longer span, then keeping the first, so
 * a character is never rendered twice.
 */

import { Fragment, useMemo } from 'react';

import { entityTypeClasses, entityTypeTint, hasDevanagari, humaniseEntityType } from '@/lib/format';
import type { Entity } from '@/lib/types';

interface Segment {
  text: string;
  entity?: Entity;
}

function buildSegments(text: string, entities: Entity[]): Segment[] {
  const inBounds = entities.filter(
    (entity) =>
      entity.char_start >= 0 &&
      entity.char_end <= text.length &&
      entity.char_end > entity.char_start,
  );

  // Longest span first so a multi-word mention wins over a nested single word.
  const ordered = [...inBounds].sort((a, b) => {
    const lengthDelta = b.char_end - b.char_start - (a.char_end - a.char_start);
    return lengthDelta !== 0 ? lengthDelta : a.char_start - b.char_start;
  });

  const claimed: Entity[] = [];
  for (const entity of ordered) {
    const overlaps = claimed.some(
      (kept) => entity.char_start < kept.char_end && entity.char_end > kept.char_start,
    );
    if (!overlaps) claimed.push(entity);
  }
  claimed.sort((a, b) => a.char_start - b.char_start);

  const segments: Segment[] = [];
  let cursor = 0;
  for (const entity of claimed) {
    if (entity.char_start > cursor) {
      segments.push({ text: text.slice(cursor, entity.char_start) });
    }
    segments.push({ text: text.slice(entity.char_start, entity.char_end), entity });
    cursor = entity.char_end;
  }
  if (cursor < text.length) segments.push({ text: text.slice(cursor) });
  return segments;
}

export function HighlightedText({
  text,
  entities,
  className = '',
}: {
  text: string;
  entities: Entity[];
  className?: string;
}) {
  const segments = useMemo(() => buildSegments(text, entities), [text, entities]);
  const isHindi = hasDevanagari(text);

  return (
    <p
      {...(isHindi ? { lang: 'hi' } : {})}
      className={`whitespace-pre-wrap break-words text-base leading-relaxed ${
        isHindi ? 'font-hindi' : ''
      } ${className}`}
    >
      {segments.map((segment, index) => {
        if (!segment.entity) {
          return <Fragment key={index}>{segment.text}</Fragment>;
        }
        const { entity } = segment;
        const label = [
          humaniseEntityType(entity.entity_type),
          entity.concept_label_en ?? undefined,
          `score ${entity.confidence.toFixed(2)}`,
          entity.is_negated ? 'detected as negated' : undefined,
        ]
          .filter(Boolean)
          .join(' \u00b7 ');
        return (
          <mark
            key={index}
            title={label}
            aria-label={label}
            style={{ ['--mention-tint' as string]: entityTypeTint(entity.entity_type) }}
            className={`mention bg-transparent ${
              entity.is_negated ? 'text-slate-500 line-through decoration-slate-400' : ''
            }`}
          >
            {segment.text}
          </mark>
        );
      })}
    </p>
  );
}

/** Colour key so the highlights above are interpretable. */
export function EntityLegend({ entities }: { entities: Entity[] }) {
  const present = useMemo(() => {
    const seen = new Map<string, number>();
    for (const entity of entities) {
      seen.set(entity.entity_type, (seen.get(entity.entity_type) ?? 0) + 1);
    }
    return [...seen.entries()].sort((a, b) => b[1] - a[1]);
  }, [entities]);

  if (present.length === 0) return null;

  return (
    <ul className="mt-3 flex flex-wrap gap-2" aria-label="Highlight colour key">
      {present.map(([type, count]) => (
        <li key={type} className={`badge ${entityTypeClasses(type)}`}>
          {humaniseEntityType(type)}
          <span className="opacity-70">{count}</span>
        </li>
      ))}
    </ul>
  );
}
