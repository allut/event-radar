// Runtime config page (/admin/runtime-config). English literals: the admin console has no i18n.
// .js extensions required: Cloudflare Pages Functions import constants as unbundled ESM.

import {
  RUNTIME_STATE_INVALID,
  RUNTIME_STATE_NOT_SUPPLIED,
  RUNTIME_STATE_OVERRIDE,
  RUNTIME_STATE_REPO_DEFAULT,
  RUNTIME_STATE_STALE,
  RUNTIME_STATE_SUPPLIED,
} from '../_generated/sharedConstants.js';

// The API lists orphaned overrides apart from the values, so it sends no state for them.
export const RUNTIME_STATE_ORPHANED = 'orphaned';

export type RuntimeState =
  | typeof RUNTIME_STATE_REPO_DEFAULT
  | typeof RUNTIME_STATE_OVERRIDE
  | typeof RUNTIME_STATE_STALE
  | typeof RUNTIME_STATE_INVALID
  | typeof RUNTIME_STATE_NOT_SUPPLIED
  | typeof RUNTIME_STATE_SUPPLIED
  | typeof RUNTIME_STATE_ORPHANED;

export const RUNTIME_STATE_STAMPS: Record<RuntimeState, string> = {
  [RUNTIME_STATE_REPO_DEFAULT]: 'Repo default',
  [RUNTIME_STATE_OVERRIDE]: 'Override',
  [RUNTIME_STATE_STALE]: 'Stale override',
  [RUNTIME_STATE_INVALID]: 'Invalid override',
  [RUNTIME_STATE_NOT_SUPPLIED]: 'Not supplied',
  [RUNTIME_STATE_SUPPLIED]: 'Supplied',
  [RUNTIME_STATE_ORPHANED]: 'Orphaned',
};

// Header tally, in order. A state with no values is left out, except the last.
export const RUNTIME_TALLY: readonly { state: RuntimeState; label: string }[] = [
  { state: RUNTIME_STATE_OVERRIDE, label: 'overrides' },
  { state: RUNTIME_STATE_SUPPLIED, label: 'supplied' },
  { state: RUNTIME_STATE_STALE, label: 'stale' },
  { state: RUNTIME_STATE_INVALID, label: 'invalid' },
  { state: RUNTIME_STATE_ORPHANED, label: 'orphaned' },
  { state: RUNTIME_STATE_NOT_SUPPLIED, label: 'not supplied' },
  { state: RUNTIME_STATE_REPO_DEFAULT, label: 'at repo default' },
];

// One table per area. An area missing here falls back to its id, with no note.
export const RUNTIME_AREAS: Readonly<Record<string, { label: string; note: string }>> = {
  operator: {
    label: 'Operator details',
    note: 'Who runs Event Radar. Private: never in the repo, so each field stays empty until an admin supplies it.',
  },
};

export const RUNTIME_CONFIG_COPY = {
  eyebrow: 'Admin / Ops',
  title: 'Runtime config',
  lede: 'Every value Event Radar lets an admin change without a deploy, one table per area.',
  tally: 'Values by state',
  loadFailed: 'Couldn’t load runtime config.',
  notSupplied: '— not supplied —',
  on: 'On',
  off: 'Off',
  nameColumn: 'Value',
  stateColumn: 'State',
  appliesColumn: 'Applies now',
  storedColumn: 'Stored override',
  orphanedHeading: 'Orphaned overrides',
  orphanedNote: 'Stored for values Event Radar no longer defines. Ignored, and kept until an admin deletes them.',
} as const;
