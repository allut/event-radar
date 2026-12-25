import {
  RUNTIME_KIND_PRIVATE,
  RUNTIME_STATE_INVALID,
  RUNTIME_STATE_NOT_SUPPLIED,
  RUNTIME_STATE_REPO_DEFAULT,
  RUNTIME_STATE_STALE,
  RUNTIME_STATE_SUPPLIED,
  RUNTIME_TYPE_BOOLEAN,
} from '../_generated/sharedConstants';
import {
  RUNTIME_CONFIG_COPY as COPY,
  type RUNTIME_STATE_ORPHANED,
  type RuntimeState,
} from '../constants/runtimeConfig';
import { relativeTimeFromNow } from '../utils/intlFormat';

export interface RuntimeValue {
  key: string;
  area: string;
  label: string;
  kind: string;
  type: string;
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

export function formatRuntimeValue(value: unknown): string {
  if (typeof value === 'string') return value;
  if (typeof value === 'boolean') return value ? COPY.on : COPY.off;
  return JSON.stringify(value);
}

export const isPrivate = (row: RuntimeValue): boolean => row.kind === RUNTIME_KIND_PRIVATE;

/** A switch: saved by its toggle, so it has no text editor and no draft. */
export const isSwitch = (row: RuntimeValue): boolean => row.type === RUNTIME_TYPE_BOOLEAN;

/** The override, or the repo default when there is none. What applies now is
 * `row.value`: an invalid override doesn't. */
export const overrideOrDefault = (row: RuntimeValue, override: unknown): unknown => override ?? row.default;

/** A stored override as text, or what "no override" means for this row. */
export function describeOverride(row: RuntimeValue, override: unknown): string {
  if (override !== null) return formatRuntimeValue(override);
  return isPrivate(row) ? COPY.notSupplied : COPY.repoDefault;
}

/** What the text editor starts from: the stored value even when invalid, so it
 * can be fixed, else the repo default. */
export function editorText(row: RuntimeValue, override: unknown): string {
  const value = overrideOrDefault(row, override);
  return value === null ? '' : formatRuntimeValue(value);
}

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
