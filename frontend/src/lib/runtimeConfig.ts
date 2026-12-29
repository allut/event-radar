import {
  LOCALE_EN,
  RANKING_WEIGHT_SUM_TOLERANCE,
  RUNTIME_KIND_PRIVATE,
  RUNTIME_STATE_INVALID,
  RUNTIME_STATE_NOT_SUPPLIED,
  RUNTIME_STATE_REPO_DEFAULT,
  RUNTIME_STATE_STALE,
  RUNTIME_STATE_SUPPLIED,
  RUNTIME_TYPE_BOOLEAN,
  RUNTIME_TYPE_CATEGORY_CAPS,
  RUNTIME_TYPE_LLM_PROVIDER,
  RUNTIME_TYPE_LONG_TEXT,
  RUNTIME_TYPE_NUMBER,
  RUNTIME_TYPE_PROVIDER_CHAIN,
  RUNTIME_TYPE_SCORE_WEIGHTS,
  RUNTIME_TYPE_SELECTORS,
} from '../_generated/sharedConstants';
import {
  RUNTIME_CONFIG_COPY as COPY,
  RUNTIME_FIELDS,
  RUNTIME_WEIGHT_DECIMALS,
  type DryRunVerdict,
  type ProviderVerdict,
  type RUNTIME_STATE_ORPHANED,
  type RuntimeState,
} from '../constants/runtimeConfig';
import { relativeTimeFromNow } from '../utils/intlFormat';
import { lineDiff } from '../utils/lineDiff';

/** One field of a value that is an object, in form order, or one item a list may hold. */
export interface RuntimeValueField {
  name: string;
  label: string;
  required: boolean;
  /** The only texts it takes. Empty when it takes any. */
  choices: string[];
}

export interface RuntimeValue {
  key: string;
  area: string;
  label: string;
  kind: string;
  type: string;
  /** Empty unless the value is an object or a list. */
  fields: RuntimeValueField[];
  state: Exclude<RuntimeState, typeof RUNTIME_STATE_ORPHANED>;
  value: unknown;
  /** The repo default; null for a private value. */
  default: unknown;
  override: unknown;
  /** The repo default a stale override was written against. */
  written_against: unknown;
  updated_at: string | null;
  /** Why what applies can't work in this environment. Never blocks a save. */
  warning: string | null;
}

/** One stored input of an LLM task, answered by the draft prompt. */
export interface PromptSample {
  id: number;
  label: string;
  verdict: DryRunVerdict;
  /** What the task's parser made of each answer; null for a draft with no usable one. */
  stored: Record<string, unknown>;
  draft: Record<string, unknown> | null;
  /** The fields that differ. */
  changed: string[];
  error: string | null;
}

export interface PromptDryRun {
  samples: PromptSample[];
}

export interface ProviderSample {
  id: number;
  label: string;
  verdict: ProviderVerdict;
  /** Null when no answer came to count. */
  completion_tokens: number | null;
  max_tokens: number;
  error: string | null;
}

interface Quota { left: number; limit: number }

/** A fact is null when the provider didn't report it. */
export interface ProviderDryRun {
  samples: ProviderSample[];
  context_window: number | null;
  requests_today: Quota | null;
  tokens_this_minute: Quota | null;
}

export interface OrphanedOverride {
  key: string;
  override: unknown;
  updated_at: string;
}

export interface RuntimeConfigResponse {
  values: RuntimeValue[];
  orphaned: OrphanedOverride[];
}

/** One change to a value, newest first. `null` means "no override". */
export interface RuntimeHistoryEntry {
  id: number;
  old: unknown;
  new: unknown;
  created_at: string;
}

/** A stored override and its version. Every write names the version it replaces. */
export interface StoredOverride {
  value: unknown;
  updated_at: string | null;
}

/** What a form's inputs hold, by field name: always text, whatever type is saved. */
export type FieldTexts = Record<string, string>;

/** What an editor holds: a text, a form or an ordered list. */
export type EditorValue = string | FieldTexts | string[];

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

/** Whether two JSON values are equal. The store returns an object's keys in its
 * own order, so their order doesn't count. */
export function sameValue(a: unknown, b: unknown): boolean {
  const canonical = (value: unknown) => JSON.stringify(value, (_, v: unknown) =>
    isObject(v) ? Object.fromEntries(Object.entries(v).sort(([x], [y]) => (x < y ? -1 : 1))) : v);
  return canonical(a) === canonical(b);
}

export function formatRuntimeValue(value: unknown): string {
  if (typeof value === 'string') return value;
  if (typeof value === 'boolean') return value ? COPY.on : COPY.off;
  return JSON.stringify(value);
}

export const isPrivate = (row: RuntimeValue): boolean => row.kind === RUNTIME_KIND_PRIVATE;

/** A switch: saved by its toggle, so it has no text editor and no draft. */
export const isSwitch = (row: RuntimeValue): boolean => row.type === RUNTIME_TYPE_BOOLEAN;

export const isSelectors = (row: RuntimeValue): boolean => row.type === RUNTIME_TYPE_SELECTORS;

const FORM_TYPES: readonly string[] = [RUNTIME_TYPE_SELECTORS, RUNTIME_TYPE_LLM_PROVIDER, RUNTIME_TYPE_CATEGORY_CAPS];

/** An object edited as a form with a field for each part, such as one source's
 * scrape selectors or one LLM provider's settings. */
export const isForm = (row: RuntimeValue): boolean => FORM_TYPES.includes(row.type);

/** One LLM provider's model and limits. */
export const isProvider = (row: RuntimeValue): boolean => row.type === RUNTIME_TYPE_LLM_PROVIDER;

/** The score weights: edited as inputs under a bar, and saved only when they add up. */
export const isWeights = (row: RuntimeValue): boolean => row.type === RUNTIME_TYPE_SCORE_WEIGHTS;

/** One number, whole or not. */
export const isNumber = (row: RuntimeValue): boolean => row.type === RUNTIME_TYPE_NUMBER;

/** An object, whose editor holds a text for each field. */
const hasFieldTexts = (row: RuntimeValue): boolean => isForm(row) || isWeights(row);

/** The LLM provider chain: edited as an ordered list. */
export const isChain = (row: RuntimeValue): boolean => row.type === RUNTIME_TYPE_PROVIDER_CHAIN;

/** An LLM prompt: edited in a textarea, and compared line by line. */
export const isLongText = (row: RuntimeValue): boolean => row.type === RUNTIME_TYPE_LONG_TEXT;

/** The override, or the repo default when there is none. What applies now is
 * `row.value`: an invalid override doesn't. */
export const overrideOrDefault = (row: RuntimeValue, override: unknown): unknown => override ?? row.default;

/** The number a text says, or null when it isn't one. */
export function typedNumber(text: string): number | null {
  const typed = text.trim();
  return /^(\d+\.?\d*|\.\d+)$/.test(typed) ? Number(typed) : null;
}

const weightFormat = new Intl.NumberFormat(LOCALE_EN, {
  minimumFractionDigits: RUNTIME_WEIGHT_DECIMALS.min,
  maximumFractionDigits: RUNTIME_WEIGHT_DECIMALS.max,
});

/** Whether the weights typed so far may be saved, and what to say about their sum. */
export function weightsSum(texts: FieldTexts): { ok: boolean; line: string } {
  const weights = Object.values(texts).map(typedNumber);
  if (weights.includes(null)) return { ok: false, line: COPY.weightsMalformed };
  const sum = weights.reduce<number>((total, weight) => total + (weight ?? 0), 0);
  const ok = Math.abs(sum - 1) <= RANKING_WEIGHT_SUM_TOLERANCE;
  return { ok, line: ok ? COPY.weightsAddUp : COPY.weightsOff(weightFormat.format(sum)) };
}

/** Whether a stored object still has the row's fields. */
const hasFields = (row: RuntimeValue, value: unknown): value is Record<string, unknown> =>
  isObject(value) && row.fields.every(({ name }) => value[name] !== undefined);

/** An object as a line for each field, or as JSON when a stored one no longer has
 * the row's fields. */
function fieldLines(row: RuntimeValue, value: unknown, fields: RuntimeValueField[]): string {
  if (!hasFields(row, value)) return formatRuntimeValue(value);
  return fields.map(({ name, label }) => COPY.fieldLine(label, formatRuntimeValue(value[name] ?? ''))).join('\n');
}

/** What a field or a list item is called: its name when Event Radar no longer
 * defines it. */
export const fieldLabel = (fields: RuntimeValueField[], name: string): string =>
  fields.find((field) => field.name === name)?.label ?? name;

/** A whole value as text: a chain with its providers' labels, a form line by line,
 * the weights in form order and a number with its unit. */
export function describeValue(row: RuntimeValue, value: unknown): string {
  if (isForm(row)) return fieldLines(row, value, row.fields);
  if (isWeights(row) && hasFields(row, value)) {
    return COPY.weights(row.fields.map(({ name }) => weightFormat.format(Number(value[name]))));
  }
  if (isNumber(row)) return COPY.number(formatRuntimeValue(value), RUNTIME_FIELDS[row.key]?.unit);
  if (!isChain(row) || !Array.isArray(value)) return formatRuntimeValue(value);
  return COPY.chain(value.map((name) => fieldLabel(row.fields, String(name))));
}

/** The fields in which `values` aren't all the same. */
function differingFields(row: RuntimeValue, ...values: unknown[]): RuntimeValueField[] {
  const [first, ...rest] = values.map((value) => (isObject(value) ? value : {}));
  return row.fields.filter(({ name }) => rest.some((value) => value[name] !== first[name]));
}

/** How many lines a long text changes from the repo default. Empty when none. */
function linesChanged(row: RuntimeValue, value: unknown): string {
  const diff = lineDiff(formatRuntimeValue(row.default), formatRuntimeValue(value));
  const count = (kind: string) => diff.filter((line) => line.kind === kind).length;
  return COPY.linesChanged(count('added'), count('removed'));
}

/** What applies now. Selectors show only what an override changes, and how many
 * there are when it changes none; a long text its first line and how much an
 * override changes. */
export function describeApplied(row: RuntimeValue): unknown {
  if (isLongText(row)) {
    const [firstLine] = formatRuntimeValue(row.value).split('\n');
    return [COPY.textPreview(firstLine), linesChanged(row, row.value)].filter(Boolean).join('\n');
  }
  if (!isSelectors(row)) return row.value === null ? null : describeValue(row, row.value);
  const changed = differingFields(row, row.default, row.value);
  return changed.length ? fieldLines(row, row.value, changed) : COPY.selectorCount(row.fields.length);
}

/** A stored override as text, or what "no override" means for this row. Forms
 * show only what differs from the repo default, and a long text how much does. */
export function describeOverride(row: RuntimeValue, override: unknown): string {
  if (override === null) return isPrivate(row) ? COPY.notSupplied : COPY.repoDefault;
  if (isLongText(row)) return linesChanged(row, override) || COPY.repoDefault;
  if (!isForm(row)) return describeValue(row, override);
  const changed = differingFields(row, row.default, override);
  return changed.length ? fieldLines(row, override, changed) : COPY.repoDefault;
}

/** The versions a stale override is reconciled from. Forms show only the
 * fields in which these differ. */
export function describeStale(row: RuntimeValue): { then: string; now: string; override: string } {
  const { written_against, default: now, override } = row;
  const changed = isForm(row) ? differingFields(row, written_against, now, override) : null;
  const describe = (value: unknown) => (changed ? fieldLines(row, value, changed) : describeValue(row, value));
  return { then: describe(written_against), now: describe(now), override: describe(override) };
}

/** One field's input text: what is stored if the field can still hold it, else
 * the repo default. */
function fieldText({ required, choices }: RuntimeValueField, stored: unknown, repoDefault: unknown): string {
  const usable = choices.length
    ? choices.includes(stored as string) || (stored === null && !required)
    : typeof stored === typeof repoDefault;
  return formatRuntimeValue((usable ? stored : repoDefault) ?? '');
}

/** What the editor starts from: the stored value even when invalid, so it can be
 * fixed, else the repo default. A field that an invalid value lacks starts from its
 * repo default, and a chain loses the providers Event Radar no longer defines. */
export function editorValue(row: RuntimeValue, override: unknown): EditorValue {
  const value = overrideOrDefault(row, override);
  if (hasFieldTexts(row)) {
    const stored = isObject(value) ? value : {};
    const defaults = row.default as Record<string, unknown>;
    return Object.fromEntries(row.fields.map((field) => [field.name, fieldText(field, stored[field.name], defaults[field.name])]));
  }
  if (isChain(row)) {
    const stored = new Set(Array.isArray(value) ? value : []);
    const known = [...stored].filter((name) => row.fields.some((field) => field.name === name));
    return (known.length ? known : row.default) as string[];
  }
  return value === null ? '' : formatRuntimeValue(value);
}

/** What a save sends for an editor's value: texts without the spaces around them,
 * and numbers where the repo default has them. A number that isn't one goes as
 * typed, for the server to refuse. */
export function savedValue(row: RuntimeValue, value: EditorValue): unknown {
  if (typeof value === 'string') return (isNumber(row) ? typedNumber(value) : null) ?? value.trim();
  if (Array.isArray(value)) return value;
  const defaults = row.default as Record<string, unknown>;
  return Object.fromEntries(row.fields.map(({ name, choices }) => {
    const text = value[name].trim();
    if (choices.length) return [name, text || null];
    return [name, (typeof defaults[name] === 'number' ? typedNumber(text) : null) ?? text];
  }));
}

/** Whether the editor starts from something other than what is stored: it repaired
 * an override from before a deploy changed the fields or the providers. Saving it
 * unchanged makes that override valid again. */
export const isRepaired = (row: RuntimeValue): boolean =>
  (hasFieldTexts(row) || isChain(row))
  && !sameValue(savedValue(row, editorValue(row, row.override)), overrideOrDefault(row, row.override));

/** What the row's state means, in a sentence. */
export function stateLine(row: RuntimeValue): string {
  const when = row.updated_at ? relativeTimeFromNow(row.updated_at) : '';
  switch (row.state) {
    case RUNTIME_STATE_NOT_SUPPLIED: return COPY.notSuppliedLine;
    case RUNTIME_STATE_SUPPLIED: return COPY.suppliedLine(when);
    case RUNTIME_STATE_INVALID: return isPrivate(row) ? COPY.invalidPrivateLine : COPY.invalidTunableLine;
    case RUNTIME_STATE_STALE: return COPY.staleLine(when);
    case RUNTIME_STATE_REPO_DEFAULT:
      return isSwitch(row) ? COPY.switchDefaultLine(formatRuntimeValue(row.default)) : COPY.defaultLine;
    default:
      return isSwitch(row)
        ? COPY.switchOverrideLine(
          formatRuntimeValue(row.override).toLowerCase(), when, formatRuntimeValue(row.default).toLowerCase(),
        )
        : COPY.overrideLine(when);
  }
}

/** One object of an answer's list, a line per field. Sorted, since the database
 * reorders a stored answer's fields and a fresh one keeps the LLM's order. */
function describeItem(item: Record<string, unknown>): string {
  const names = Object.keys(item).sort();
  return ['title', ...names.filter((name) => name !== 'title')]
    .filter((name) => name in item)
    .map((name) => {
      const value = item[name];
      return COPY.fieldLine(name, value !== null && typeof value === 'object' ? JSON.stringify(value) : describeAnswer(value));
    })
    .join('\n');
}

/** One field of an LLM answer as text: a list on one line, a list of objects as a
 * block each, and texts by language on a line each. */
export function describeAnswer(value: unknown): string {
  if (typeof value === 'boolean') return value ? COPY.yes : COPY.no;
  if (value === null || value === undefined || value === '') return COPY.none;
  if (Array.isArray(value)) {
    if (value.length === 0) return COPY.none;
    return value.every((item) => item !== null && typeof item === 'object')
      ? value.map(describeItem).join('\n\n')
      : value.join(', ');
  }
  if (typeof value === 'object') {
    return Object.entries(value)
      .map(([name, items]) => COPY.fieldLine(name, Array.isArray(items) ? items.join('; ') : String(items)))
      .join('\n');
  }
  return String(value);
}
