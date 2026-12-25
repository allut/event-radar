import {
  RUNTIME_CONFIG_COPY,
  type RUNTIME_STATE_ORPHANED,
  type RuntimeState,
} from '../constants/runtimeConfig';

export interface RuntimeValue {
  key: string;
  area: string;
  label: string;
  kind: string;
  type: string;
  state: Exclude<RuntimeState, typeof RUNTIME_STATE_ORPHANED>;
  value: unknown;
  override: unknown;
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
  if (typeof value === 'boolean') return value ? RUNTIME_CONFIG_COPY.on : RUNTIME_CONFIG_COPY.off;
  return JSON.stringify(value);
}

/** A stored override as text, or the "not supplied" copy when there is none. */
export function describeOverride(value: unknown): string {
  return value === null ? RUNTIME_CONFIG_COPY.notSupplied : formatRuntimeValue(value);
}

/** What the text editor starts from: the stored value even when invalid, so it can be fixed. */
export function editorText(value: unknown): string {
  return value === null ? '' : formatRuntimeValue(value);
}
