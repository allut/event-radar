import {
  DRY_RUN_VERDICT_FAIL,
  DRY_RUN_VERDICT_PASS,
  DRY_RUN_VERDICT_WARNING,
  LOCALE_EN,
  SELECTOR_FIELD_DATE,
  TALLINN_TZ,
} from '../_generated/sharedConstants';
import { toLocaleCode } from '../constants/core';
import {
  CARD_OUTCOMES,
  RUNTIME_CONFIG_COPY as COPY,
  SELECTOR_CARD_FIELDS,
  SELECTOR_DATE_FORMAT,
  type CardOutcome,
} from '../constants/runtimeConfig';
import { cachedDateTimeFormat } from '../utils/intlFormat';

/** What one side found on a card, by field name; null where it found nothing. */
type CardFields = Record<string, string | null>;

export interface SelectorCard {
  id: number;
  label: string | null;
  /** Null for a side that doesn't find the card. */
  stored: CardFields | null;
  draft: CardFields | null;
  changed: string[];
  /** The fields the draft finds nothing for, and those of them it alone misses. */
  missing: string[];
  newly_missing: string[];
}

export interface SelectorDryRun {
  /** Null when there was no page to try the draft on. */
  verdict: typeof DRY_RUN_VERDICT_PASS | typeof DRY_RUN_VERDICT_WARNING | typeof DRY_RUN_VERDICT_FAIL | null;
  stored_count: number;
  draft_count: number;
  /** The required fields the draft finds on no card. */
  empty_fields: string[];
  detail_error: string | null;
  cards: SelectorCard[];
}

const fieldNames = (names: string[]) => names.map((name) => (SELECTOR_CARD_FIELDS[name] ?? name).toLowerCase());

export const foundOn = (result: SelectorDryRun, side: 'stored' | 'draft', name: string): number =>
  result.cards.filter((card) => card[side]?.[name]).length;

/** Why the draft got its verdict, the main reason first. */
export function verdictReasons(result: SelectorDryRun, listed: boolean): string[] {
  const { cards, stored_count, draft_count, empty_fields, detail_error } = result;
  if (!listed) {
    const { missing, newly_missing } = cards[0];
    if (missing.length === 0) return [COPY.tryDescriptionFound];
    return [newly_missing.length > 0 ? COPY.tryDescriptionLost : COPY.tryDescriptionNeither];
  }
  if (draft_count === 0) return [COPY.tryNoCards(stored_count)];
  const gaps = cards.filter(({ missing }) => missing.length > 0).length;
  const lost = cards.filter(({ stored, newly_missing }) => stored && newly_missing.length > 0).length;
  const onNewCards = cards.filter(({ stored, newly_missing }) => !stored && newly_missing.length > 0).length;
  const shared = gaps - lost - onNewCards;
  const reasons: string[] = [];
  if (empty_fields.length > 0) {
    reasons.push(COPY.tryEmptyFields(fieldNames(empty_fields)));
  } else {
    if (draft_count < stored_count) reasons.push(COPY.tryFewerCards(draft_count, stored_count - draft_count));
    if (lost > 0) reasons.push(COPY.tryNewGaps(lost));
    if (onNewCards > 0) reasons.push(COPY.tryNewCardGaps(onNewCards));
    if (shared > 0) reasons.push(COPY.trySharedGaps(shared));
    if (detail_error) reasons.push(`${detail_error} ${COPY.tryNoDescription}`);
    if (reasons.length === 0) reasons.push(COPY.tryAllFound(draft_count));
  }
  if (stored_count === 0) reasons.push(COPY.tryStoredFindNone);
  return reasons;
}

export function cardOutcome({ stored, draft, changed }: SelectorCard): CardOutcome {
  if (!draft) return 'lost';
  if (!stored) return 'found';
  return changed.length > 0 ? 'differs' : 'same';
}

/** What happened to a card, or to `count` cards it happened to alike. */
export function cardNote(card: SelectorCard, count = 1): string {
  const outcome = cardOutcome(card);
  if (outcome === 'lost') return COPY.tryOnlyStored(count);
  const changed = card.changed.filter((name) => !card.missing.includes(name));
  const notes = [
    card.missing.length > 0 && COPY.tryMissing(fieldNames(card.missing)),
    changed.length > 0 && COPY.tryChanged(fieldNames(changed)),
  ].filter(Boolean);
  if (notes.length > 0) return notes.join(' · ');
  return outcome === 'found' ? COPY.tryOnlyDraft(count) : COPY.trySameCard;
}

/** Cards that came out alike, together, the ones to look at first on top. */
export function groupCards(cards: SelectorCard[]): SelectorCard[][] {
  const groups = new Map<string, SelectorCard[]>();
  for (const card of cards) {
    const key = cardOutcome(card) + cardNote(card);
    groups.set(key, [...(groups.get(key) ?? []), card]);
  }
  const place = ([card]: SelectorCard[]) => CARD_OUTCOMES.indexOf(cardOutcome(card));
  return [...groups.values()].sort((a, b) => place(a) - place(b));
}

export function describeCardField(name: string, value: string | null): string {
  if (value === null) return COPY.none;
  if (name !== SELECTOR_FIELD_DATE) return value;
  return cachedDateTimeFormat(toLocaleCode(LOCALE_EN), 'selector-dry-run', SELECTOR_DATE_FORMAT, TALLINN_TZ).format(new Date(value));
}
