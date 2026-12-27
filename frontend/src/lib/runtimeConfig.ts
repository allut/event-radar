import {
  RUNTIME_KIND_PRIVATE,
  RUNTIME_STATE_INVALID,
  RUNTIME_STATE_NOT_SUPPLIED,
  RUNTIME_STATE_REPO_DEFAULT,
  RUNTIME_STATE_STALE,
  RUNTIME_STATE_SUPPLIED,
  RUNTIME_TYPE_BOOLEAN,
  RUNTIME_TYPE_LONG_TEXT,
  RUNTIME_TYPE_SELECTORS,
} from '../_generated/sharedConstants';
import {
  RUNTIME_CONFIG_COPY as COPY,
  type RUNTIME_STATE_ORPHANED,
  type RuntimeState,
} from '../constants/runtimeConfig';
import { relativeTimeFromNow } from '../utils/intlFormat';
import { lineDiff } from '../utils/lineDiff';

/** One field of a value that is an object, in form order. */
export interface RuntimeValueField {
  name: string;
  label: string;
  required: boolean;
}

export interface RuntimeValue {
  key: string;
  area: string;
  label: string;
  kind: string;
  type: string;
  /** Empty unless the value is an object. */
  fields: RuntimeValueField[];
  state: Exclude<RuntimeState, typeof RUNTIME_STATE_ORPHANED>;
  value: unknown;
  /** The repo default; null for a private value. */
  default: unknown;
  override: unknown;
  /** The repo default a stale override was written against. */
  written_against: unknown;
  updated_at: string | null;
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

/** A source's scrape selectors by field name. */
export type SelectorSet = Record<string, string>;

/** What an editor holds: a text, or one source's selectors. */
export type EditorValue = string | SelectorSet;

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

/** One source's scrape selectors: edited as a form with a field for each. */
export const isSelectors = (row: RuntimeValue): boolean => row.type === RUNTIME_TYPE_SELECTORS;

/** An LLM prompt: edited in a textarea, and compared line by line. */
export const isLongText = (row: RuntimeValue): boolean => row.type === RUNTIME_TYPE_LONG_TEXT;

/** The override, or the repo default when there is none. What applies now is
 * `row.value`: an invalid override doesn't. */
export const overrideOrDefault = (row: RuntimeValue, override: unknown): unknown => override ?? row.default;

/** A selector set as a line for each field, or as JSON when a stored one no
 * longer has the row's fields. */
function selectorLines(row: RuntimeValue, value: unknown, fields: RuntimeValueField[]): string {
  if (!isObject(value) || row.fields.some(({ name }) => typeof value[name] !== 'string')) return formatRuntimeValue(value);
  return fields.map(({ name, label }) => COPY.selectorLine(label, value[name] as string)).join('\n');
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
  if (!isSelectors(row)) return row.value;
  const changed = differingFields(row, row.default, row.value);
  return changed.length ? selectorLines(row, row.value, changed) : COPY.selectorCount(row.fields.length);
}

/** A stored override as text, or what "no override" means for this row. Selectors
 * show only what differs from the repo default, and a long text how much does. */
export function describeOverride(row: RuntimeValue, override: unknown): string {
  if (override === null) return isPrivate(row) ? COPY.notSupplied : COPY.repoDefault;
  if (isLongText(row)) return linesChanged(row, override) || COPY.repoDefault;
  if (!isSelectors(row)) return formatRuntimeValue(override);
  const changed = differingFields(row, row.default, override);
  return changed.length ? selectorLines(row, override, changed) : COPY.repoDefault;
}

/** The versions a stale override is reconciled from. Selectors show only the
 * fields in which these differ. */
export function describeStale(row: RuntimeValue): { then: string; now: string; override: string } {
  const { written_against, default: now, override } = row;
  const changed = isSelectors(row) ? differingFields(row, written_against, now, override) : null;
  const describe = (value: unknown) => (changed ? selectorLines(row, value, changed) : formatRuntimeValue(value));
  return { then: describe(written_against), now: describe(now), override: describe(override) };
}

/** What the editor starts from: the stored value even when invalid, so it can be
 * fixed, else the repo default. A selector that an invalid value lacks starts from
 * its repo default. */
export function editorValue(row: RuntimeValue, override: unknown): EditorValue {
  const value = overrideOrDefault(row, override);
  if (isSelectors(row)) {
    const stored = isObject(value) ? value : {};
    const defaults = row.default as SelectorSet;
    return Object.fromEntries(row.fields.map(({ name }) => {
      const selector = stored[name];
      return [name, typeof selector === 'string' ? selector : defaults[name]];
    }));
  }
  return value === null ? '' : formatRuntimeValue(value);
}

/** Whether the form starts from something other than what is stored: it filled in
 * or left out a selector of an override from before a deploy changed the fields.
 * Saving it unchanged makes that override valid again. */
export const isRepaired = (row: RuntimeValue): boolean =>
  isSelectors(row) && !sameValue(editorValue(row, row.override), overrideOrDefault(row, row.override));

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
