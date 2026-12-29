// Runtime config page (/admin/runtime-config). English literals: the admin console has no i18n.
// .js extensions required: Cloudflare Pages Functions import constants as unbundled ESM.

import {
  DRY_RUN_MAX_PER_HOUR,
  DRY_RUN_MAX_PER_MINUTE,
  DRY_RUN_VERDICT_DIFFERS,
  DRY_RUN_VERDICT_FAIL,
  DRY_RUN_VERDICT_PASS,
  DRY_RUN_VERDICT_TRUNCATED,
  DRY_RUN_VERDICT_WARNING,
  LLM_DRY_RUN_SAMPLES,
  OPERATOR_VAT_NUMBER_PATTERN,
  RUNTIME_KEY_DAILY5_CATEGORY_CAPS,
  RUNTIME_KEY_FORYOU_MIN_AFFINITY,
  RUNTIME_KEY_OPERATOR_NAME,
  RUNTIME_KEY_OPERATOR_REGISTRY_CODE,
  RUNTIME_KEY_OPERATOR_SEAT,
  RUNTIME_KEY_OPERATOR_VAT_NUMBER,
  RUNTIME_KEY_RECENCY_DECAY_DAYS,
  RUNTIME_KEY_SCORE_WEIGHTS,
  RUNTIME_STATE_INVALID,
  RUNTIME_STATE_NOT_SUPPLIED,
  RUNTIME_STATE_OVERRIDE,
  RUNTIME_STATE_REPO_DEFAULT,
  RUNTIME_STATE_STALE,
  RUNTIME_STATE_SUPPLIED,
  SELECTOR_FIELD_DATE,
  SELECTOR_FIELD_DESCRIPTION,
  SELECTOR_FIELD_IMAGE,
  SELECTOR_FIELD_LINK,
  SELECTOR_FIELD_TITLE,
  SELECTOR_FIELD_VENUE,
} from '../_generated/sharedConstants.js';
import { PROMOTION_REGISTRY_CODE_RE } from './promotions.js';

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
// `saved` and `removed` end the toast by saying when a change applies, where that
// is the same for the whole area. Otherwise each field's `applies` does.
export const RUNTIME_AREAS: Readonly<Record<string, { label: string; note: string; saved?: string; removed?: string }>> = {
  operator: {
    label: 'Operator details',
    note: 'Who runs Event Radar. Private: never in the repo, so each field stays empty until an admin supplies it.',
    saved: 'Emails and invoices use the new value now; the website after the next production build.',
    removed: 'Emails and invoices stop using it now; the website after the next production build.',
  },
  sources: {
    label: 'Sources',
    note: 'A source that is off is neither ingested nor refetched; its published events stay live until they age out. Retired sources aren’t listed.',
    saved: 'A running job follows it from its next source or event.',
    removed: 'A running job follows it from its next source or event.',
  },
  ranking: {
    label: 'Ranking',
    note: 'How events are scored and picked for the Daily 5 and for Explore. The public ranking page names the signals in order, so the weights can’t change that order without a deploy.',
  },
  prompts: {
    label: 'LLM prompts',
    note: 'What each task asks the LLM. Keep every {placeholder}, directly inside its <tag> where it has one, and write {{ and }} for braces the LLM should see. A changed prompt can’t reuse the answers to the old one.',
    saved: 'A running job uses it from its next item.',
    removed: 'A running job uses the repo default from its next item.',
  },
  llm: {
    label: 'LLM providers',
    note: 'A prompt goes to the first provider in the chain, then to the next one if it fails. A provider left out is off. A change applies from the next prompt, and cached answers are kept.',
    saved: 'It applies from the next prompt; cached answers are kept.',
    removed: 'The repo default applies from the next prompt; cached answers are kept.',
  },
  selectors: {
    label: 'Scrape selectors',
    note: 'The CSS selectors that find each field on a source’s pages. When a site changes its markup, fix them here.',
    saved: 'A running scrape uses it from its next page.',
    removed: 'A running scrape uses the repo default from its next page.',
  },
};

// What an open row says about its field. `format` is checked while typing, so a
// typo doesn't cost an authenticator code; the server checks every value again.
export const RUNTIME_FIELDS: Readonly<Record<string, {
  hint?: string;
  shownOn?: string;
  /** When a change applies, where the area can't say it for every value. */
  applies?: string;
  /** What a number counts. */
  unit?: string;
  format?: { re: RegExp; message: string };
}>> = {
  [RUNTIME_KEY_OPERATOR_NAME]: {
    hint: 'The full registered name, legal form included, such as “Näide OÜ”.',
    shownOn: 'Privacy notice, Organizer terms, site footer, notice emails and invoices',
  },
  [RUNTIME_KEY_OPERATOR_REGISTRY_CODE]: {
    shownOn: 'Organizer terms, site footer, notice emails and invoices',
    format: { re: PROMOTION_REGISTRY_CODE_RE, message: 'Must be 8 digits.' },
  },
  [RUNTIME_KEY_OPERATOR_SEAT]: {
    hint: 'The registered address.',
    shownOn: 'Privacy notice, Organizer terms, site footer, notice emails and invoices',
  },
  [RUNTIME_KEY_OPERATOR_VAT_NUMBER]: {
    shownOn: 'Organizer terms, site footer, notice emails and invoices',
    format: { re: new RegExp(`^(?:${OPERATOR_VAT_NUMBER_PATTERN})$`), message: 'Must be EE followed by 9 digits.' },
  },
  [RUNTIME_KEY_SCORE_WEIGHTS]: {
    hint: 'Every weight must be more than 0, and Recency and Feedback must be equal. Signed-out readers have no feedback, so its weight is shared out among Recency, Quality and Locality.',
    applies: 'Applies from the next Daily 5 build, and in Explore within a minute.',
  },
  [RUNTIME_KEY_RECENCY_DECAY_DAYS]: {
    hint: 'How far ahead an event stops scoring for being soon.',
    applies: 'Applies from the next Daily 5 build, and in Explore within a minute.',
    unit: 'days',
  },
  [RUNTIME_KEY_DAILY5_CATEGORY_CAPS]: {
    hint: 'How many of the five may share a category. The backfill cap takes over when the first pick finds fewer than five.',
    applies: 'Applies from the next Daily 5 build.',
  },
  [RUNTIME_KEY_FORYOU_MIN_AFFINITY]: {
    hint: 'For you hides events that match a reader’s tastes less than this, from 0 to 1. A reader with no tastes set matches everything at 0.5. Above 0.5, For you is empty for them.',
    applies: 'Applies in Explore within a minute.',
  },
};

// Two decimals at least, and no float noise.
export const RUNTIME_WEIGHT_DECIMALS = { min: 2, max: 9 } as const;

// Longer than the shared toast delay: the message says when the change applies.
export const RUNTIME_TOAST_CLEAR_DELAY_MS = 8000;

// A line diff folds a run of more unchanged lines than this.
export const RUNTIME_DIFF_LONGEST_RUN = 4;
export const RUNTIME_DIFF_MARKS = { same: '  ', fold: '  ', removed: '− ', added: '+ ' } as const;

const NONE = '(none)';
const cardCount = (n: number) => `${n} ${n === 1 ? 'card' : 'cards'}`;
const eitherOf = (names: string[]) => names.join(', ').replace(/, ([^,]*)$/, ' or $1');
const lineCount = (n: number) => `${n} ${n === 1 ? 'line' : 'lines'}`;

// A dry run's verdict on one input: its stamp, and its name in the tally, in order.
export type DryRunVerdict =
  | typeof DRY_RUN_VERDICT_PASS
  | typeof DRY_RUN_VERDICT_DIFFERS
  | typeof DRY_RUN_VERDICT_FAIL;
export interface VerdictTexts<Verdict extends string> { verdict: Verdict; stamp: string; tally: string }
export const DRY_RUN_VERDICTS: readonly VerdictTexts<DryRunVerdict>[] = [
  { verdict: DRY_RUN_VERDICT_PASS, stamp: 'Pass', tally: 'pass' },
  { verdict: DRY_RUN_VERDICT_DIFFERS, stamp: 'Differs', tally: 'differ' },
  { verdict: DRY_RUN_VERDICT_FAIL, stamp: 'Fails', tally: 'fail' },
];
// The same for a provider dry run, which has no stored answer to differ from.
export type ProviderVerdict =
  | typeof DRY_RUN_VERDICT_PASS
  | typeof DRY_RUN_VERDICT_TRUNCATED
  | typeof DRY_RUN_VERDICT_FAIL;
export const PROVIDER_VERDICTS: readonly VerdictTexts<ProviderVerdict>[] = [
  { verdict: DRY_RUN_VERDICT_PASS, stamp: 'Pass', tally: 'pass' },
  { verdict: DRY_RUN_VERDICT_TRUNCATED, stamp: 'Truncated', tally: 'truncated' },
  { verdict: DRY_RUN_VERDICT_FAIL, stamp: 'Fails', tally: 'fail' },
];

// A selector dry run's one verdict on the draft.
export const SELECTOR_VERDICT_STAMPS = {
  [DRY_RUN_VERDICT_PASS]: 'Pass',
  [DRY_RUN_VERDICT_WARNING]: 'Warning',
  [DRY_RUN_VERDICT_FAIL]: 'Fails',
} as const;
// What became of one card, the ones to look at first on top.
export const CARD_OUTCOMES = ['lost', 'differs', 'found', 'same'] as const;
export type CardOutcome = (typeof CARD_OUTCOMES)[number];
export const CARD_OUTCOME_STAMPS: Record<CardOutcome, string> = { lost: 'Lost', differs: 'Differs', found: 'New', same: 'Same' };
// What the selectors find on a card. Only the first card's event page is tried, for its description.
export const LISTING_CARD_FIELDS = [
  SELECTOR_FIELD_TITLE, SELECTOR_FIELD_DATE, SELECTOR_FIELD_VENUE, SELECTOR_FIELD_IMAGE, SELECTOR_FIELD_LINK,
] as const;
export const SELECTOR_CARD_FIELDS: Record<string, string> = {
  [SELECTOR_FIELD_TITLE]: 'Title',
  [SELECTOR_FIELD_DATE]: 'Date',
  [SELECTOR_FIELD_VENUE]: 'Venue',
  [SELECTOR_FIELD_IMAGE]: 'Image',
  [SELECTOR_FIELD_LINK]: 'Link',
  [SELECTOR_FIELD_DESCRIPTION]: 'Description',
};
// Of those, the ones that hold a URL.
export const SELECTOR_URL_FIELDS: readonly string[] = [SELECTOR_FIELD_IMAGE, SELECTOR_FIELD_LINK];
// The selector only a source with a listing page has.
export const SELECTOR_LISTING_FIELD = 'card';
export const SELECTOR_DATE_FORMAT: Intl.DateTimeFormatOptions = {
  weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit',
};

// The fields an LLM task's parser returns. One missing here shows its own name.
export const LLM_ANSWER_FIELDS: Readonly<Record<string, string>> = {
  categories: 'Categories',
  vibes: 'Vibes',
  why_go_bullets: 'Why go (untranslated)',
  why_go_localized: 'Why go',
  quality_score: 'Quality',
  language_detected: 'Language',
  price_min: 'Lowest price',
  price_max: 'Highest price',
  currency: 'Currency',
  has_free_tier: 'Has a free tier',
  explicit: 'Explicit',
  non_event: 'Not an event',
  in_target_city: 'In the Tallinn area',
  promotion_restriction: 'Promotion restriction',
  same: 'Same event',
  venue_name: 'Venue name',
  venue_address: 'Venue address',
  events: 'Events',
};

export const RUNTIME_CONFIG_COPY = {
  eyebrow: 'Admin / Ops',
  title: 'Runtime config',
  lede: 'Every value Event Radar lets an admin change without a deploy, one table per area. Open a row to edit it.',
  tally: 'Values by state',
  loadFailed: 'Couldn’t load runtime config.',
  notSupplied: '— not supplied —',
  on: 'On',
  off: 'Off',
  nameColumn: 'Value',
  stateColumn: 'State',
  appliesColumn: 'Applies now',
  storedColumn: 'Stored override',
  actionColumn: 'Action',
  edit: 'Edit',
  details: 'Details',
  close: 'Close',
  save: 'Save',
  discard: 'Discard changes',
  clear: 'Clear',
  reset: 'Reset to default',
  repoDefault: 'Repo default',
  selectorCount: (n: number) => `${n} ${n === 1 ? 'selector' : 'selectors'}`,
  none: NONE,
  fieldLine: (label: string, value: string) => `${label}: ${value || NONE}`,
  chain: (labels: string[]) => labels.join(' → '),
  moveUp: 'Up',
  moveUpLabel: (label: string) => `Move ${label} up`,
  moveDown: 'Down',
  moveDownLabel: (label: string) => `Move ${label} down`,
  drop: 'Drop',
  dropLabel: (label: string) => `Drop ${label}`,
  chainOff: (labels: string[]) =>
    `Off: ${labels.join(', ')}. To bring one back, discard your changes, reset to the default or restore an earlier version.`,
  number: (value: string, unit?: string) => (unit ? `${value} ${unit}` : value),
  weights: (values: string[]) => values.join(' · '),
  weightsAddUp: 'Adds up to 1.00',
  weightsOff: (sum: string) => `Adds up to ${sum}; needs 1.00`,
  weightsMalformed: 'Each weight must be a number, such as 0.45',
  textPreview: (firstLine: string) => `${firstLine}…`,
  linesChanged: (added: number, removed: number) =>
    [added && `${lineCount(added)} added`, removed && `${added ? removed : lineCount(removed)} removed`]
      .filter(Boolean).join(', '),
  diffFold: (n: number) => `⋯ ${lineCount(n)} unchanged`,
  draftDiff: 'Changes from the repo default',
  sameAsDefault: 'Same as the repo default.',
  staleDiff: 'What the new default changed',
  conflictDiff: 'Stored now against yours',
  conflictDiffKey: 'Lines marked − are stored now, + are yours.',
  optional: 'optional',
  backToDefault: 'Use it',
  backToDefaultLabel: (label: string) => `Use the repo default for ${label}`,
  delete: 'Delete',
  deleted: (key: string) => `Deleted the orphaned override ${key}.`,
  notSuppliedLine: 'Not supplied. Legal pages show a placeholder, and everything else that needs it is withheld.',
  suppliedLine: (when: string) => `Supplied ${when}.`,
  invalidPrivateLine: 'The stored value fails its checks, so it counts as not supplied.',
  invalidTunableLine: 'The stored value fails its checks, so the repo default applies.',
  defaultLine: 'No admin has changed it.',
  switchDefaultLine: (state: string) => `${state} by default. No admin has changed it.`,
  overrideLine: (when: string) => `Changed by an admin ${when}. Applies instead of the repo default.`,
  switchOverrideLine: (state: string, when: string, byDefault: string) =>
    `Switched ${state} by an admin ${when}. Repo default: ${byDefault}.`,
  staleLine: (when: string) =>
    `The repo default changed in a deploy after this override was written ${when}. The override still applies.`,
  staleThen: 'Default when it was written',
  staleNow: 'Repo default now',
  staleOverride: 'Override (applies)',
  keepMine: 'Keep mine',
  useNewDefault: 'Use the new default',
  startAgain: 'Start again from the new default',
  shownOn: (places: string) => `Shown on: ${places}.`,
  history: 'History',
  historyEmpty: 'No changes yet.',
  historyFailed: 'Couldn’t load the history.',
  historyWhen: 'When',
  historyChange: 'Change',
  historySetTo: 'Set to',
  historySaved: 'Saved',
  historyCleared: 'Cleared',
  historyReset: 'Reset',
  historyCurrent: 'Current',
  restore: 'Restore',
  restoreLabel: (value: string, when: string) => `Restore ${value} from ${when}`,
  stepUpTitle: 'Confirm with your authenticator',
  stepUpLead: {
    save: (label: string) => `Enter the current code from your authenticator app to save “${label}”.`,
    clear: (label: string) => `Enter the current code from your authenticator app to clear “${label}”.`,
    restore: (label: string) => `Enter the current code from your authenticator app to restore “${label}”.`,
  },
  stepUpCode: 'Authenticator code',
  stepUpConfirm: 'Confirm',
  cancel: 'Cancel',
  toast: { save: 'Saved', restore: 'Restored', clear: 'Cleared', reset: 'Reset to default', on: 'Switched on', off: 'Switched off' },
  conflictTitle: (label: string) => `${label} changed while you were editing`,
  conflictLead: 'Someone else saved it first, so your change wasn’t saved.',
  conflictTheirs: 'Stored now',
  conflictMine: 'Yours',
  keepTheirs: 'Keep theirs, drop mine',
  keepEditing: 'Keep editing',
  saveMine: 'Save mine over theirs',
  tryDraft: 'Try draft',
  tryingDraft: 'Trying…',
  tryPrompt: `Run your draft on this prompt’s ${LLM_DRY_RUN_SAMPLES} newest inputs and compare it with the stored answers. Nothing is saved.`,
  tryRunning: 'Asking the LLM providers. This can take a minute.',
  tryProvider: (provider: string) => `Classify the ${LLM_DRY_RUN_SAMPLES} newest inputs with ${provider} alone, using this draft. It costs ${LLM_DRY_RUN_SAMPLES} requests and saves nothing.`,
  tryProviderRunning: (provider: string) => `Asking ${provider}. This can take a minute.`,
  tryProviderNoSamples: 'Nothing to try it on yet. No event has a stored classify answer whose input is unchanged.',
  tryCutOff: 'Cut off before the answer was complete',
  tryOfTokens: (max: string) => ` of ${max} tokens`,
  tryContextWindow: 'Context window',
  tryTokens: (n: string) => `${n} tokens`,
  tryRequestsToday: 'Requests left today',
  tryTokensThisMinute: 'Tokens left this minute',
  tryLeft: (left: string, limit: string) => `${left} of ${limit}`,
  tryLimited: `Too many tries: ${DRY_RUN_MAX_PER_MINUTE} a minute and ${DRY_RUN_MAX_PER_HOUR} an hour. You can still save.`,
  tryFailed: 'The run didn’t finish. Try again, or save without it.',
  tryOutdated: 'You’ve edited the draft since this run.',
  tryNoSamples: 'Nothing to try it on yet. This prompt has no stored answer whose input is unchanged.',
  tryChanged: (fields: string[]) => `Changed: ${fields.map((field) => field.charAt(0).toLowerCase() + field.slice(1)).join(', ')}`,
  trySame: 'Same answer',
  tryField: 'Field',
  tryStored: 'Stored answer',
  tryDrafted: 'Your draft',
  tryNoAnswer: 'No usable answer',
  trySelectors: 'Run your draft on the live listing and its first event page, next to the stored selectors. Nothing is saved.',
  tryEventSelectors: 'Run your draft on the page of a recent Fienta event, next to the stored selectors. Nothing is saved.',
  trySiteRunning: 'Loading the site. This can take a minute.',
  trySiteDown: (reason: string) => `${reason} Try again later, or save without it.`,
  tryNoEvent: 'Nothing to try it on yet. Fienta has no upcoming event in Event Radar.',
  tryStoredSelectors: 'Stored selectors',
  tryFoundOn: 'Found on',
  tryCards: 'Cards',
  tryNoCard: 'Card not found',
  tryNoTitle: '(no title)',
  tryMoreCards: (n: number) => `${n} more ${n === 1 ? 'card' : 'cards'}`,
  tryAllFound: (n: number) => `Every field is there on all ${cardCount(n)}.`,
  tryNoCards: (stored: number) => `Your draft finds no cards. The stored selectors find ${stored}.`,
  tryStoredFindNone: 'The stored selectors find no cards.',
  tryEmptyFields: (fields: string[]) => `No card has a ${eitherOf(fields)}. An ingest would drop them all.`,
  tryFewerCards: (n: number, fewer: number) => `Your draft finds ${cardCount(n)}, ${fewer} fewer than the stored selectors.`,
  tryNewGaps: (n: number) => `${cardCount(n)} ${n === 1 ? 'misses' : 'miss'} a field that the stored selectors find.`,
  tryNewCardGaps: (n: number) => `${cardCount(n)} that only your draft finds ${n === 1 ? 'misses' : 'miss'} a field.`,
  trySharedGaps: (n: number) => `${cardCount(n)} ${n === 1 ? 'misses' : 'miss'} a field, as with the stored selectors.`,
  tryNoDescription: 'The description wasn’t tried.',
  tryDescriptionFound: 'Your draft finds the description.',
  tryDescriptionLost: 'Your draft finds no description on this page.',
  tryDescriptionNeither: 'Neither finds a description on this page.',
  tryOnlyStored: (n: number) => `Only the stored selectors find ${n === 1 ? 'it' : 'them'}`,
  tryOnlyDraft: (n: number) => `Only your draft finds ${n === 1 ? 'it' : 'them'}`,
  tryMissing: (fields: string[]) => `No ${eitherOf(fields)}`,
  trySameCard: 'Same in both',
  show: 'Show',
  hide: 'Hide',
  yes: 'Yes',
  no: 'No',
  orphanedHeading: 'Orphaned overrides',
  orphanedNote: 'Stored for values Event Radar no longer defines. Ignored, and kept until an admin deletes them.',
} as const;
