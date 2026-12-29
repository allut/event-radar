import { describe, it, expect, beforeEach } from 'vitest';
import { fireEvent, screen, within } from '@testing-library/react';
import {
  ApiError,
  AT_REPO_DEFAULT,
  GROQ,
  GROQ_SETTINGS as SETTINGS,
  mockPost,
  mockPut,
  openRuntimeRow,
  serveRuntimeConfig,
} from '../../test/runtimeConfigPage';

const CHAIN = {
  ...AT_REPO_DEFAULT,
  area: 'llm',
  key: 'llm.provider_order',
  label: 'Provider chain',
  type: 'provider_chain',
  fields: [{ name: 'groq', label: 'Groq', required: false, choices: [] }],
  value: ['groq'],
  default: ['groq'],
};

const PASSED = { id: 1, label: 'Jazz Night', verdict: 'pass', completion_tokens: 379, max_tokens: 1400, error: null };
const TRUNCATED = {
  id: 2, label: 'Quiz Night', verdict: 'truncated', completion_tokens: 1400, max_tokens: 1400, error: 'groq: truncated — no content',
};
const FAILED = {
  id: 3, label: 'Poker Night', verdict: 'fail', completion_tokens: null, max_tokens: 1400, error: 'groq: 429 rate-limited',
};
const NO_FACTS = { context_window: null, requests_today: null, tokens_this_minute: null };
const FACTS = {
  context_window: 131072,
  requests_today: { left: 0, limit: 100 },
  tokens_this_minute: { left: 2310, limit: 8000 },
};

describe('Trying draft provider settings', () => {
  beforeEach(() => serveRuntimeConfig(() => ({ values: [CHAIN, GROQ] })));

  const slot = () => screen.getByRole('region', { name: 'Try draft' });
  const tryButton = () => within(slot()).getByRole('button', { name: 'Try draft' });
  const setMaxTokens = (value: string) =>
    fireEvent.change(screen.getByRole('textbox', { name: 'Max tokens' }), { target: { value } });
  /** Opens the row, raises max tokens and tries it. */
  async function tryDraft(result: unknown) {
    mockPost.mockResolvedValue(result);
    const user = await openRuntimeRow('Edit Groq');
    setMaxTokens('1400');
    await user.click(tryButton());
    return user;
  }
  const sample = async (label: string) => {
    const item = (await within(slot()).findByText(label)).closest('li');
    return within(item as HTMLElement);
  };
  const facts = () => within(slot()).queryAllByRole('definition').map((fact) => fact.textContent);

  it('says what a run costs, sends the unsaved settings and sums up the verdicts', async () => {
    await tryDraft({ samples: [PASSED, TRUNCATED, FAILED, { ...PASSED, id: 4 }], ...FACTS });
    expect(within(slot()).getByText(
      'Classify the 5 newest inputs with Groq alone, using this draft. It costs 5 requests and saves nothing.',
    )).toBeInTheDocument();
    expect(mockPost).toHaveBeenCalledExactlyOnceWith(
      '/admin/runtime-config/llm.provider.groq/dry-run', { value: { ...SETTINGS, max_tokens: 1400 } },
    );
    expect(await within(slot()).findByRole('status')).toHaveTextContent('2 pass · 1 truncated · 1 fail');
    expect(mockPut).not.toHaveBeenCalled();
  });

  it('shows each answer’s tokens against max tokens', async () => {
    await tryDraft({ samples: [PASSED, TRUNCATED], ...NO_FACTS });
    const jazz = await sample('Jazz Night');
    expect(jazz.getByText('Pass')).toBeInTheDocument();
    expect(jazz.getByText(/tokens/)).toHaveTextContent('379 of 1,400 tokens');
    const quiz = await sample('Quiz Night');
    expect(quiz.getByText('Truncated')).toBeInTheDocument();
    expect(quiz.getByText('Cut off before the answer was complete')).toBeInTheDocument();
    expect(quiz.getByText(/ tokens/)).toHaveTextContent('1,400 of 1,400 tokens');
  });

  it('says why an input failed, with no tokens when none were counted', async () => {
    await tryDraft({ samples: [FAILED], ...NO_FACTS });
    const poker = await sample('Poker Night');
    expect(poker.getByText('Fails')).toBeInTheDocument();
    expect(poker.getByText('groq: 429 rate-limited')).toBeInTheDocument();
    expect(poker.queryByText(/tokens/)).not.toBeInTheDocument();
  });

  it('shows the facts the provider reports, a spent quota included', async () => {
    await tryDraft({ samples: [PASSED], ...FACTS });
    await sample('Jazz Night');
    expect(within(slot()).getAllByRole('term').map((term) => term.textContent)).toEqual([
      'Context window', 'Requests left today', 'Tokens left this minute',
    ]);
    expect(facts()).toEqual(['131,072 tokens', '0 of 100', '2,310 of 8,000']);
  });

  it('leaves out the facts it doesn’t report', async () => {
    await tryDraft({ samples: [PASSED], ...NO_FACTS, context_window: 8192 });
    await sample('Jazz Night');
    expect(facts()).toEqual(['8,192 tokens']);
  });

  it('says when a result is for an earlier draft', async () => {
    await tryDraft({ samples: [PASSED], ...NO_FACTS });
    await sample('Jazz Night');
    const outdated = 'You’ve edited the draft since this run.';
    expect(within(slot()).queryByText(outdated)).not.toBeInTheDocument();
    setMaxTokens('500');
    expect(within(slot()).getByText(outdated)).toBeInTheDocument();
  });

  it('names the provider while it runs', async () => {
    mockPost.mockReturnValue(new Promise(() => {}));
    const user = await openRuntimeRow('Edit Groq');
    await user.click(tryButton());
    expect(within(slot()).getByRole('status')).toHaveTextContent('Asking Groq. This can take a minute.');
  });

  it('says when there is nothing to try it on', async () => {
    await tryDraft({ samples: [], ...NO_FACTS });
    expect(await within(slot()).findByRole('status')).toHaveTextContent(
      'Nothing to try it on yet. No event has a stored classify answer whose input is unchanged.',
    );
    expect(facts()).toEqual([]);
  });

  it('says when the provider has no API key', async () => {
    const message = 'Groq has no API key in this environment, so it can’t be tried.';
    mockPost.mockRejectedValue(new ApiError(422, message));
    const user = await openRuntimeRow('Edit Groq');
    await user.click(tryButton());
    expect(await within(slot()).findByRole('alert')).toHaveTextContent(message);
  });

  it('isn’t offered for the chain', async () => {
    await openRuntimeRow('Edit Provider chain');
    expect(screen.queryByRole('region', { name: 'Try draft' })).not.toBeInTheDocument();
  });
});
