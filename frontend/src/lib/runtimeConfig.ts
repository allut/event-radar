import {
  RUNTIME_KIND_PRIVATE,
  RUNTIME_STATE_INVALID,
  RUNTIME_STATE_NOT_SUPPLIED,
  RUNTIME_STATE_REPO_DEFAULT,
  RUNTIME_STATE_STALE,
  RUNTIME_STATE_SUPPLIED,
  RUNTIME_TYPE_BOOLEAN,
  RUNTIME_TYPE_LLM_PROVIDER,
  RUNTIME_TYPE_LONG_TEXT,
  RUNTIME_TYPE_PROVIDER_CHAIN,
  RUNTIME_TYPE_SELECTORS,
} from '../_generated/sharedConstants';
import {
  RUNTIME_CONFIG_COPY as COPY,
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

const isSelectors = (row: RuntimeValue): boolean => row.type === RUNTIME_TYPE_SELECTORS;

/** One source's scrape selectors, or one LLM provider's settings: edited as a
 * form with a field for each. */
export const isForm = (row: RuntimeValue): boolean => isSelectors(row) || row.type === RUNTIME_TYPE_LLM_PROVIDER;

/** The LLM provider chain: edited as an ordered list. */
export const isChain = (row: RuntimeValue): boolean => row.type === RUNTIME_TYPE_PROVIDER_CHAIN;

/** An LLM prompt: edited in a textarea, and compared line by line. */
export const isLongText = (row: RuntimeValue): boolean => row.type === RUNTIME_TYPE_LONG_TEXT;

/** The override, or the repo default when there is none. What applies now is
 * `row.value`: an invalid override doesn't. */
export const overrideOrDefault = (row: RuntimeValue, override: unknown): unknown => override ?? row.default;

/** An object as a line for each field, or as JSON when a stored one no longer has
 * the row's fields. */
function fieldLines(row: RuntimeValue, value: unknown, fields: RuntimeValueField[]): string {
  if (!isObject(value) || row.fields.some(({ name }) => value[name] === undefined)) return formatRuntimeValue(value);
  return fields.map(({ name, label }) => COPY.fieldLine(label, formatRuntimeValue(value[name] ?? ''))).join('\n');
}

/** What a field or a list item is called: its name when Event Radar no longer
 * defines it. */
export const fieldLabel = (fields: RuntimeValueField[], name: string): string =>
  fields.find((field) => field.name === name)?.label ?? name;

/** A whole value as text: a chain with its providers' labels, a form line by line. */
export function describeValue(row: RuntimeValue, value: unknown): string {
  if (isForm(row)) return fieldLines(row, value, row.fields);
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
  if (!isSelectors(row)) return isForm(row) || isChain(row) ? describeValue(row, row.value) : row.value;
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
  if (isForm(row)) {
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
 * and a form's texts in the types of its repo default. A number that isn't one goes
 * as typed, for the server to refuse. */
export function savedValue(row: RuntimeValue, value: EditorValue): unknown {
  if (typeof value === 'string') return value.trim();
  if (Array.isArray(value)) return value;
  const defaults = row.default as Record<string, unknown>;
  return Object.fromEntries(row.fields.map(({ name, choices }) => {
    const text = value[name].trim();
    if (choices.length) return [name, text || null];
    return [name, typeof defaults[name] === 'number' && /^\d+$/.test(text) ? Number(text) : text];
  }));
}

/** Whether the editor starts from something other than what is stored: it repaired
 * an override from before a deploy changed the fields or the providers. Saving it
 * unchanged makes that override valid again. */
export const isRepaired = (row: RuntimeValue): boolean =>
  (isForm(row) || isChain(row))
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
