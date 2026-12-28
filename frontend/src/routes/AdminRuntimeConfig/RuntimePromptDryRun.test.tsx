import { describe, it, expect, beforeEach } from 'vitest';
import { fireEvent, screen, within } from '@testing-library/react';
import {
  ApiError,
  AT_REPO_DEFAULT,
  mockPost,
  mockPut,
  openRuntimeRow,
  serveRuntimeConfig,
} from '../../test/runtimeConfigPage';

const CLASSIFY = {
  ...AT_REPO_DEFAULT,
  key: 'prompts.classify',
  area: 'prompts',
  label: 'Classify prompt',
  type: 'long_text',
  fields: [],
  value: 'Classify this.',
  default: 'Classify this.',
};
const DECAY = {
  ...AT_REPO_DEFAULT,
  key: 'ranking.recency_decay_days',
  area: 'ranking',
  label: 'Recency decay',
  type: 'number',
  fields: [],
  value: 21,
  default: 21,
};
const DRAFT = 'Classify this. Quiz nights are alternative.';

const ANSWER = {
  categories: ['workshops'],
  quality_score: 0.5,
  price_min: 0,
  currency: null,
  has_free_tier: false,
  why_go_localized: { en: ['Loud', 'Late'], et: [], ru: ['Громко'] },
};
const PASSED = { id: 1, label: 'Jazz Night', verdict: 'pass', stored: ANSWER, draft: ANSWER, changed: [], error: null };
const DIFFERED = {
  id: 2,
  label: 'Quiz Night',
  verdict: 'differs',
  stored: ANSWER,
  draft: { ...ANSWER, categories: ['alternative', 'comedy'] },
  changed: ['categories'],
  error: null,
};
const FAILED = {
  id: 3, label: 'Poker Night', verdict: 'fail', stored: ANSWER, draft: null, changed: [], error: 'groq: 429 rate-limited',
};

describe('Trying a draft prompt', () => {
  beforeEach(() => serveRuntimeConfig(() => ({ values: [CLASSIFY, DECAY] })));

  const slot = () => screen.getByRole('region', { name: 'Try draft' });
  const tryButton = () => within(slot()).getByRole('button', { name: 'Try draft' });
  const save = () => screen.getByRole('button', { name: 'Save' });
  const rewrite = (value: string) =>
    fireEvent.change(screen.getByRole('textbox', { name: 'Classify prompt' }), { target: { value } });
  /** Opens the row, rewrites the prompt and tries it. */
  async function tryDraft() {
    const user = await openRuntimeRow('Edit Classify prompt');
    rewrite(DRAFT);
    await user.click(tryButton());
    return user;
  }
  const sample = async (label: string) => {
    const item = (await within(slot()).findByText(label)).closest('li');
    return within(item as HTMLElement);
  };
  const cells = (row: HTMLElement) => within(row).getAllByRole('cell').map((cell) => cell.textContent);

  it('sends the unsaved draft and sums up the verdicts', async () => {
    mockPost.mockResolvedValue({ samples: [PASSED, DIFFERED, FAILED, { ...PASSED, id: 4 }] });
    await tryDraft();
    expect(mockPost).toHaveBeenCalledExactlyOnceWith('/admin/runtime-config/prompts.classify/dry-run', { value: DRAFT });
    expect(await within(slot()).findByRole('status')).toHaveTextContent('2 pass · 1 differ · 1 fail');
    expect(mockPut).not.toHaveBeenCalled();
  });

  it('shows the stored answer next to the draft’s, changed fields first', async () => {
    mockPost.mockResolvedValue({ samples: [PASSED, { ...DIFFERED, changed: ['quality_score'], draft: { ...ANSWER, quality_score: 0.75 } }] });
    await tryDraft();
    const quiz = await sample('Quiz Night');
    expect(quiz.getByText('Differs')).toBeInTheDocument();
    expect(quiz.getByText('Changed: quality')).toBeInTheDocument();
    const [, first, second] = quiz.getAllByRole('row');
    expect(within(first).getByRole('rowheader')).toHaveTextContent('Quality');
    expect(cells(first)).toEqual(['0.5', '0.75']);
    expect(cells(second)).toEqual(['workshops', 'workshops']);
  });

  it('writes out every kind of answer', async () => {
    mockPost.mockResolvedValue({ samples: [DIFFERED] });
    await tryDraft();
    const quiz = await sample('Quiz Night');
    const stored = (field: string) => cells(quiz.getByRole('row', { name: new RegExp(`^${field} `) }))[0];
    expect(cells(quiz.getByRole('row', { name: /^Categories / }))[1]).toBe('alternative, comedy');
    expect(stored('Lowest price')).toBe('0');
    expect(stored('Currency')).toBe('(none)');
    expect(stored('Has a free tier')).toBe('No');
    expect(stored('Why go')).toBe('en: Loud; Late\net: (none)\nru: Громко');
  });

  it('lists the events a newsletter answer found', async () => {
    // The database reorders a stored answer's keys; a fresh one keeps the LLM's order.
    const stored = [{ price_min: 0, starts_at: null, title: 'Jazz' }, { title: 'Blues' }];
    const draft = [{ title: 'Jazz', starts_at: null, price_min: 5, tags: { mood: ['calm'] } }];
    mockPost.mockResolvedValue({
      samples: [{ ...DIFFERED, stored: { events: stored }, draft: { events: draft }, changed: ['events'] }],
    });
    await tryDraft();
    const quiz = await sample('Quiz Night');
    expect(cells(quiz.getByRole('row', { name: /^Events / }))).toEqual([
      'title: Jazz\nprice_min: 0\nstarts_at: (none)\n\ntitle: Blues',
      'title: Jazz\nprice_min: 5\nstarts_at: (none)\ntags: {"mood":["calm"]}',
    ]);
  });

  it('tells translated reasons to go from untranslated ones', async () => {
    mockPost.mockResolvedValue({
      samples: [{
        ...DIFFERED,
        stored: { why_go_localized: { en: ['Loud'] }, in_target_city: true },
        draft: { why_go_bullets: ['Loud'], why_go_localized: null, in_target_city: false },
        changed: ['why_go_bullets', 'why_go_localized', 'in_target_city'],
      }],
    });
    await tryDraft();
    const quiz = await sample('Quiz Night');
    expect(quiz.getByText('Changed: why go (untranslated), why go, in the Tallinn area')).toBeInTheDocument();
  });

  it('opens the first answer that didn’t pass, and leaves the rest closed', async () => {
    mockPost.mockResolvedValue({ samples: [PASSED, DIFFERED, FAILED] });
    const user = await tryDraft();
    await sample('Quiz Night');
    const open = () => within(slot()).getAllByRole('group').map((group) => (group as HTMLDetailsElement).open);
    expect(open()).toEqual([false, true, false]);
    await user.click(within(slot()).getByText('Poker Night'));
    expect(open()).toEqual([false, true, true]);
  });

  it('says why an input failed', async () => {
    mockPost.mockResolvedValue({ samples: [FAILED] });
    await tryDraft();
    const poker = await sample('Poker Night');
    expect(poker.getByText('Fails')).toBeInTheDocument();
    expect(poker.getByText('groq: 429 rate-limited')).toBeInTheDocument();
    expect(poker.getByText('No usable answer')).toBeInTheDocument();
  });

  it('keeps Save enabled during a run and after a failed one', async () => {
    let finish: (result: unknown) => void = () => {};
    mockPost.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    const user = await tryDraft();
    expect(within(slot()).getByRole('button', { name: 'Trying…' })).toBeDisabled();
    expect(within(slot()).getByRole('status')).toHaveTextContent('Asking the LLM providers.');
    expect(save()).toBeEnabled();
    finish({ samples: [FAILED] });
    await sample('Poker Night');
    expect(save()).toBeEnabled();
    await user.click(save());
    expect(mockPut).toHaveBeenCalledExactlyOnceWith(
      '/admin/runtime-config/prompts.classify', { value: DRAFT, expected_updated_at: null },
    );
  });

  it.each([
    ['a refused draft', new ApiError(422, 'Classify prompt must contain {title}'), 'Classify prompt must contain {title}'],
    ['too many tries', new ApiError(429, 'Request failed'), 'Too many tries: 3 a minute and 20 an hour. You can still save.'],
    ['a lost connection', new TypeError('Failed to fetch'), 'The run didn’t finish. Try again, or save without it.'],
  ])('explains %s', async (_, error, message) => {
    mockPost.mockRejectedValue(error);
    await tryDraft();
    expect(await within(slot()).findByRole('alert')).toHaveTextContent(message);
    expect(save()).toBeEnabled();
    expect(tryButton()).toBeEnabled();
  });

  it('says when a result is for an earlier draft', async () => {
    mockPost.mockResolvedValue({ samples: [PASSED] });
    await tryDraft();
    await sample('Jazz Night');
    const outdated = 'You’ve edited the draft since this run.';
    expect(within(slot()).queryByText(outdated)).not.toBeInTheDocument();
    rewrite(`${DRAFT} More.`);
    expect(within(slot()).getByText(outdated)).toBeInTheDocument();
    rewrite(DRAFT);
    expect(within(slot()).queryByText(outdated)).not.toBeInTheDocument();
  });

  it('says when there is nothing to try it on', async () => {
    mockPost.mockResolvedValue({ samples: [] });
    await tryDraft();
    expect(await within(slot()).findByRole('status')).toHaveTextContent('Nothing to try it on yet.');
  });

  it('is offered only where a draft can be tried', async () => {
    await openRuntimeRow('Edit Recency decay');
    expect(screen.queryByRole('region', { name: 'Try draft' })).not.toBeInTheDocument();
  });
});
