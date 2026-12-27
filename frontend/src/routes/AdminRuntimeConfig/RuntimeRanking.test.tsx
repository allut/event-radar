import { describe, it, expect, beforeEach } from 'vitest';
import { screen, within } from '@testing-library/react';
import type { UserEvent } from '@testing-library/user-event';
import {
  ApiError,
  AT_REPO_DEFAULT,
  FIRST,
  type HistoryEntry,
  mockPut,
  openRuntimeConfig,
  openRuntimeRow,
  overridden,
  SECOND,
  serveRuntimeConfig,
} from '../../test/runtimeConfigPage';

const url = (key: string) => `/admin/runtime-config/${key}`;
const field = (name: string, label: string) => ({ name, label, required: true, choices: [] as string[] });

const DEFAULT_WEIGHTS = { affinity: 0.45, recency: 0.2, feedback: 0.2, quality: 0.1, locality: 0.05 };
const WEIGHTS = {
  ...AT_REPO_DEFAULT,
  area: 'ranking',
  key: 'ranking.score_weights',
  label: 'Score weights',
  type: 'score_weights',
  fields: [
    field('affinity', 'Persona affinity'),
    field('recency', 'Recency'),
    field('feedback', 'Feedback'),
    field('quality', 'Quality'),
    field('locality', 'Locality'),
  ],
  value: DEFAULT_WEIGHTS as unknown,
  default: DEFAULT_WEIGHTS as unknown,
};
type Row = typeof WEIGHTS;

const DECAY: Row = {
  ...WEIGHTS, key: 'ranking.recency_decay_days', label: 'Recency decay', type: 'number', fields: [], value: 21, default: 21,
};
const DEFAULT_CAPS = { max_per_category: 2, backfill_max_per_category: 3 };
const CAPS: Row = {
  ...WEIGHTS,
  key: 'ranking.daily5_category_caps',
  label: 'Daily 5 category caps',
  type: 'category_caps',
  fields: [field('max_per_category', 'Max per category'), field('backfill_max_per_category', 'Backfill max per category')],
  value: DEFAULT_CAPS,
  default: DEFAULT_CAPS,
};
const FORYOU: Row = {
  ...DECAY, key: 'ranking.foryou_min_affinity', label: 'For-you threshold', value: 0.4, default: 0.4,
};

/** What the mocked server holds; a test changes it before a refetch. */
let weights: Row;
let decay: Row;
let foryou: Row;
let history: HistoryEntry[];

describe('Editing the ranking values', () => {
  beforeEach(() => {
    weights = WEIGHTS;
    decay = DECAY;
    foryou = FORYOU;
    history = [];
    serveRuntimeConfig(() => ({ values: [weights, decay, CAPS, foryou], history }));
  });

  const openRow = (label: string) => openRuntimeRow(`Edit ${label}`);
  const ledgerRow = (key: RegExp) => screen.getByRole('row', { name: key });
  const input = (name: string) => screen.getByRole('textbox', { name });
  const save = () => screen.getByRole('button', { name: 'Save' });

  async function retype(user: UserEvent, name: string, text: string) {
    await user.clear(input(name));
    await user.type(input(name), text);
  }

  it('shows what applies in one table', async () => {
    await openRuntimeConfig('Ranking');
    expect(within(ledgerRow(/score_weights/)).getByText('0.45 · 0.20 · 0.20 · 0.10 · 0.05')).toBeInTheDocument();
    expect(within(ledgerRow(/recency_decay_days/)).getByText('21 days')).toBeInTheDocument();
    expect(within(ledgerRow(/category_caps/)).getByText(/Max per category: 2/).textContent)
      .toBe('Max per category: 2\nBackfill max per category: 3');
    expect(within(ledgerRow(/foryou_min_affinity/)).getByText('0.4')).toBeInTheDocument();
  });

  it.each([
    ['Score weights', /Applies from the next Daily 5 build, and in Explore within a minute\./],
    ['Recency decay', /Applies from the next Daily 5 build, and in Explore within a minute\./],
    ['Daily 5 category caps', /Applies from the next Daily 5 build\./],
    ['For-you threshold', /Applies in Explore within a minute\./],
  ])('says when a change to %s applies', async (label, when) => {
    await openRow(label);
    expect(screen.getByText(when)).toBeInTheDocument();
  });

  describe('the score weights', () => {
    it('blocks Save until the five add up to 1.00', async () => {
      const user = await openRow('Score weights');
      expect(screen.getByText('Adds up to 1.00')).toBeInTheDocument();
      expect(save()).toBeDisabled();

      await retype(user, 'Persona affinity', '0.4');
      expect(screen.getByText('Adds up to 0.95; needs 1.00')).toBeInTheDocument();
      expect(save()).toBeDisabled();
      await user.type(input('Persona affinity'), '{Enter}');
      expect(mockPut).not.toHaveBeenCalled();

      await retype(user, 'Quality', '.15');
      expect(screen.getByText('Adds up to 1.00')).toBeInTheDocument();
      mockPut.mockImplementation(async () => {
        weights = overridden(WEIGHTS, { ...DEFAULT_WEIGHTS, affinity: 0.4, quality: 0.15 });
      });
      await user.click(save());
      expect(mockPut).toHaveBeenCalledExactlyOnceWith(url(WEIGHTS.key), {
        value: { ...DEFAULT_WEIGHTS, affinity: 0.4, quality: 0.15 },
        expected_updated_at: null,
      });
      expect(await screen.findByRole('status')).toHaveTextContent(
        'Saved: Score weights. Applies from the next Daily 5 build, and in Explore within a minute.',
      );
      expect(within(ledgerRow(/score_weights/)).getByText('0.40 · 0.20 · 0.20 · 0.15 · 0.05')).toBeInTheDocument();
    });

    it('accepts weights whose float sum is a hair off 1', async () => {
      const user = await openRow('Score weights');
      // Added one by one these come to 0.9999999999999999.
      for (const [name, text] of [
        ['Persona affinity', '0.7'], ['Recency', '0.1'], ['Feedback', '0.1'], ['Quality', '0.08'], ['Locality', '0.02'],
      ]) await retype(user, name, text);
      expect(screen.getByText('Adds up to 1.00')).toBeInTheDocument();
      expect(save()).toBeEnabled();
    });

    it('never rounds a sum that is off to 1.00', async () => {
      const user = await openRow('Score weights');
      await retype(user, 'Persona affinity', '0.4504');
      expect(screen.getByText('Adds up to 1.0004; needs 1.00')).toBeInTheDocument();
      expect(save()).toBeDisabled();
    });

    it.each(['', '0,45', '-0.45', 'lots'])('blocks Save on a weight typed as “%s”', async (text) => {
      const user = await openRow('Score weights');
      await user.clear(input('Persona affinity'));
      if (text) await user.type(input('Persona affinity'), text);
      expect(screen.getByText('Each weight must be a number, such as 0.45')).toBeInTheDocument();
      expect(save()).toBeDisabled();
    });

    it('shows why the server refused an order the ranking page doesn’t give', async () => {
      const user = await openRow('Score weights');
      await retype(user, 'Recency', '0.25');
      await retype(user, 'Feedback', '0.15');
      const refusal = 'Score weights must keep the order the public ranking page gives';
      mockPut.mockRejectedValue(new ApiError(422, refusal));
      await user.click(save());
      expect(await screen.findByText(refusal)).toBeInTheDocument();
      expect(input('Recency')).toHaveValue('0.25');
    });

    it('compares both versions when someone else saved first', async () => {
      const user = await openRow('Score weights');
      await retype(user, 'Persona affinity', '0.4');
      await retype(user, 'Quality', '0.15');
      const theirs = { ...DEFAULT_WEIGHTS, affinity: 0.47, quality: 0.08 };
      mockPut.mockImplementationOnce(async () => {
        weights = overridden(WEIGHTS, theirs, { updated_at: SECOND });
        throw new ApiError(409, 'Changed', undefined, undefined, { current: { value: theirs, updated_at: SECOND } });
      });
      await user.click(save());
      const dialog = await screen.findByRole('dialog', { name: 'Score weights changed while you were editing' });
      expect(within(dialog).getByText('Stored now').nextSibling).toHaveTextContent('0.47 · 0.20 · 0.20 · 0.08 · 0.05');
      expect(within(dialog).getByText('Yours').nextSibling).toHaveTextContent('0.40 · 0.20 · 0.20 · 0.15 · 0.05');
    });

    it('lists an earlier version to restore', async () => {
      const old = { ...DEFAULT_WEIGHTS, affinity: 0.425, quality: 0.125 };
      history = [{ id: 1, old: null, new: old, created_at: FIRST }];
      const user = await openRow('Score weights');
      await user.click(await screen.findByRole('button', { name: /^Restore 0\.425 · 0\.20 · 0\.20 · 0\.125 · 0\.05 from/ }));
      expect(mockPut).toHaveBeenCalledExactlyOnceWith(url(WEIGHTS.key), { value: old, expected_updated_at: null });
    });
  });

  describe('a number', () => {
    it('saves as a number', async () => {
      const user = await openRow('Recency decay');
      await retype(user, 'Recency decay', ' 14 ');
      await user.click(save());
      expect(mockPut).toHaveBeenCalledExactlyOnceWith(url(DECAY.key), { value: 14, expected_updated_at: null });
    });

    it('saves a threshold of 0', async () => {
      const user = await openRow('For-you threshold');
      await retype(user, 'For-you threshold', '0');
      await user.click(save());
      expect(mockPut).toHaveBeenCalledExactlyOnceWith(url(FORYOU.key), { value: 0, expected_updated_at: null });
    });

    it('can’t be saved empty', async () => {
      const user = await openRow('Recency decay');
      await user.clear(input('Recency decay'));
      expect(save()).toBeDisabled();
    });

    it('goes as typed when it isn’t one, for the server to refuse', async () => {
      const user = await openRow('Recency decay');
      await retype(user, 'Recency decay', 'two weeks');
      const refusal = 'Recency decay must be a whole number from 1 to 90';
      mockPut.mockRejectedValue(new ApiError(422, refusal));
      await user.click(save());
      expect(mockPut.mock.calls[0][1]).toMatchObject({ value: 'two weeks' });
      expect(await screen.findByText(refusal)).toBeInTheDocument();
      expect(input('Recency decay')).toHaveValue('two weeks');
    });

    it('warns that a threshold above 0.5 empties For you for readers with no tastes set', async () => {
      await openRow('For-you threshold');
      expect(screen.getByText(/Above 0\.5, For you is empty/)).toBeInTheDocument();
    });
  });

  it('saves both category caps as one value', async () => {
    const user = await openRow('Daily 5 category caps');
    await retype(user, 'Backfill max per category', '4');
    await user.click(save());
    expect(mockPut).toHaveBeenCalledExactlyOnceWith(url(CAPS.key), {
      value: { max_per_category: 2, backfill_max_per_category: 4 },
      expected_updated_at: null,
    });
  });
});
