import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AdminApp from '../AdminApp';
import { ApiError } from '../../api/client';
import { ROUTES } from '../../constants/routes';
import { setAdminSignedInHint } from '../../lib/adminAuth';
import { renderWithProviders } from '../../test/utils';

vi.mock('../../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/client')>()),
  adminApi: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
}));

import { adminApi } from '../../api/client';
const mockGet = vi.mocked(adminApi.get);
const mockPut = vi.mocked(adminApi.put);

const CHAIN_URL = '/admin/runtime-config/llm.provider_order';
const GROQ_URL = '/admin/runtime-config/llm.provider.groq';
const FIRST = '2026-12-01T10:00:00.000001+00:00';
const SECOND = '2026-12-02T10:00:00.000002+00:00';

const BASE = {
  area: 'llm',
  kind: 'tunable',
  state: 'repo_default',
  override: null as unknown,
  written_against: null as unknown,
  updated_at: null as string | null,
  warning: null as string | null,
};
const ORDER = ['groq', 'cloudflare', 'third'];
const CHAIN = {
  ...BASE,
  key: 'llm.provider_order',
  label: 'Provider chain',
  type: 'provider_chain',
  fields: [
    { name: 'groq', label: 'Groq', required: false, choices: [] as string[] },
    { name: 'cloudflare', label: 'Cloudflare Workers AI', required: false, choices: [] },
    { name: 'third', label: 'Third', required: false, choices: [] },
  ],
  value: ORDER as unknown,
  default: ORDER as unknown,
};
type Row = typeof CHAIN;

const SETTINGS = { model: 'openai/gpt-oss-120b', max_tokens: 900, reasoning_effort: 'low' as string | null };
const GROQ: Row = {
  ...BASE,
  key: 'llm.provider.groq',
  label: 'Groq',
  type: 'llm_provider',
  fields: [
    { name: 'model', label: 'Model', required: true, choices: [] },
    { name: 'max_tokens', label: 'Max tokens', required: true, choices: [] },
    { name: 'reasoning_effort', label: 'Reasoning effort', required: false, choices: ['low', 'medium', 'high'] },
  ],
  value: SETTINGS,
  default: SETTINGS,
};

const overridden = (row: Row, override: unknown, rest: Partial<Row> = {}): Row =>
  ({ ...row, state: 'override', value: override, override, updated_at: FIRST, ...rest });

/** What the mocked server holds; a test changes it before a refetch. */
let chain: Row;
let groq: Row;
let history: { id: number; old: unknown; new: unknown; created_at: string }[];

describe('Editing the LLM providers', () => {
  beforeEach(() => {
    for (const mock of [mockGet, mockPut]) mock.mockReset();
    setAdminSignedInHint();
    chain = CHAIN;
    groq = GROQ;
    history = [];
    mockGet.mockImplementation(async (path: string) =>
      path.endsWith('/history') ? { history } : { values: [chain, groq], orphaned: [] });
  });

  afterEach(() => localStorage.clear());

  async function openPage() {
    const user = userEvent.setup();
    renderWithProviders(<AdminApp />, { route: ROUTES.adminRuntimeConfig });
    await screen.findByRole('table', { name: 'LLM providers' });
    return user;
  }

  async function openRow(label: string) {
    const user = await openPage();
    await user.click(screen.getByRole('button', { name: `Edit ${label}` }));
    return user;
  }

  const button = (name: string) => screen.getByRole('button', { name });
  const save = () => button('Save');

  it('says that a change applies from the next prompt and keeps cached answers', async () => {
    await openPage();
    expect(screen.getByText(/from the next prompt.*cached answers are kept/i)).toBeInTheDocument();
  });

  describe('the chain', () => {
    const ledgerRow = () => screen.getByRole('row', { name: /llm\.provider_order/ });
    const listed = () => within(screen.getByRole('list', { name: 'Provider chain' }))
      .getAllByRole('listitem').map((item) => item.firstChild?.textContent);

    it('shows the providers in order', async () => {
      await openRow('Provider chain');
      expect(within(ledgerRow()).getByText('Groq → Cloudflare Workers AI → Third')).toBeInTheDocument();
      expect(listed()).toEqual(['Groq', 'Cloudflare Workers AI', 'Third']);
      expect(button('Move Groq up')).toBeDisabled();
      expect(button('Move Third down')).toBeDisabled();
      expect(save()).toBeDisabled();
    });

    it('reorders and drops providers, and saves them as one list', async () => {
      const user = await openRow('Provider chain');
      await user.click(button('Move Groq down'));
      expect(listed()).toEqual(['Cloudflare Workers AI', 'Groq', 'Third']);
      expect(button('Move Groq down')).toHaveFocus();
      await user.click(button('Move Groq down'));
      expect(listed()).toEqual(['Cloudflare Workers AI', 'Third', 'Groq']);
      // Down is off at the end, so the focus stays with Groq on Up.
      expect(button('Move Groq up')).toHaveFocus();
      await user.click(button('Drop Third'));
      expect(listed()).toEqual(['Cloudflare Workers AI', 'Groq']);
      expect(button('Drop Groq')).toHaveFocus();

      mockPut.mockImplementation(async () => { chain = overridden(CHAIN, ['cloudflare', 'groq']); });
      await user.click(save());
      expect(mockPut).toHaveBeenCalledExactlyOnceWith(CHAIN_URL, {
        value: ['cloudflare', 'groq'],
        expected_updated_at: null,
      });
      expect(await screen.findByRole('status')).toHaveTextContent(
        'Saved: Provider chain. It applies from the next prompt; cached answers are kept.',
      );
      expect(within(ledgerRow()).getByText('Cloudflare Workers AI → Groq')).toBeInTheDocument();
    });

    it('names a dropped provider as off, with no way to add one', async () => {
      const user = await openRow('Provider chain');
      expect(screen.queryByText(/^Off:/)).not.toBeInTheDocument();
      await user.click(button('Drop Groq'));
      expect(screen.getByText(/^Off: Groq\./)).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /add/i })).not.toBeInTheDocument();
      await user.click(button('Discard changes'));
      expect(listed()).toEqual(['Groq', 'Cloudflare Workers AI', 'Third']);
    });

    it('keeps the last provider', async () => {
      chain = overridden(CHAIN, ['cloudflare', 'groq']);
      const user = await openRow('Provider chain');
      await user.click(button('Drop Cloudflare Workers AI'));
      expect(listed()).toEqual(['Groq']);
      expect(button('Drop Groq')).toBeDisabled();
      expect(screen.getByRole('list', { name: 'Provider chain' })).toHaveFocus();
    });

    it('shows the server’s warning in the row and still saves', async () => {
      chain = { ...CHAIN, warning: 'No listed provider has an API key in this environment.' };
      const user = await openRow('Provider chain');
      expect(within(ledgerRow()).getByText(/No listed provider has an API key/)).toBeInTheDocument();
      await user.click(button('Move Groq down'));
      expect(save()).toBeEnabled();
    });

    it('opens an invalid chain on the providers Event Radar still knows', async () => {
      chain = { ...CHAIN, state: 'invalid', override: ['retired', 'cloudflare'], updated_at: FIRST };
      const user = await openRow('Provider chain');
      expect(listed()).toEqual(['Cloudflare Workers AI']);
      await user.click(save());
      expect(mockPut).toHaveBeenCalledExactlyOnceWith(CHAIN_URL, {
        value: ['cloudflare'],
        expected_updated_at: FIRST,
      });
    });

    it('names the providers of a stale chain and starts again from the new default', async () => {
      chain = overridden(CHAIN, ['cloudflare'], { state: 'stale', written_against: ['groq', 'cloudflare'] });
      const user = await openRow('Provider chain');
      const compared = screen.getByRole('group', { name: 'Stale override' });
      expect(within(compared).getByText('Default when it was written').nextSibling)
        .toHaveTextContent('Groq → Cloudflare Workers AI');
      expect(within(compared).getByText('Override (applies)').nextSibling).toHaveTextContent(/^Cloudflare Workers AI$/);
      await user.click(button('Start again from the new default'));
      expect(listed()).toEqual(['Groq', 'Cloudflare Workers AI', 'Third']);
      expect(screen.getByRole('list', { name: 'Provider chain' })).toHaveFocus();
    });
  });

  describe('a provider', () => {
    const ledgerRow = () => screen.getByRole('row', { name: /llm\.provider\.groq/ });
    const model = () => screen.getByRole('textbox', { name: 'Model' });
    const maxTokens = () => screen.getByRole('textbox', { name: 'Max tokens' });
    const effort = () => screen.getByRole('combobox', { name: /^Reasoning effort/ });

    async function retype(user: ReturnType<typeof userEvent.setup>, input: HTMLElement, text: string) {
      await user.clear(input);
      await user.type(input, text);
    }

    it('shows every setting that applies', async () => {
      groq = overridden(GROQ, { ...SETTINGS, reasoning_effort: null });
      await openPage();
      expect(within(ledgerRow()).getByText(/Model/).textContent)
        .toBe('Model: openai/gpt-oss-120b\nMax tokens: 900\nReasoning effort: (none)');
    });

    it('saves the settings with their types', async () => {
      const user = await openRow('Groq');
      expect(save()).toBeDisabled();
      await retype(user, model(), ' new/model ');
      await retype(user, maxTokens(), '1200');
      await user.selectOptions(effort(), 'high');
      mockPut.mockResolvedValue(undefined);
      await user.click(save());
      expect(mockPut).toHaveBeenCalledExactlyOnceWith(GROQ_URL, {
        value: { model: 'new/model', max_tokens: 1200, reasoning_effort: 'high' },
        expected_updated_at: null,
      });
    });

    it('sends no reasoning effort as null', async () => {
      const user = await openRow('Groq');
      await user.selectOptions(effort(), '(none)');
      await user.click(save());
      expect(mockPut).toHaveBeenCalledExactlyOnceWith(GROQ_URL, {
        value: { ...SETTINGS, reasoning_effort: null },
        expected_updated_at: null,
      });
    });

    it('goes back to the repo default of one setting', async () => {
      const user = await openRow('Groq');
      await user.selectOptions(effort(), 'high');
      expect(effort()).toHaveAccessibleDescription(/^Repo default: low/);
      await user.click(button('Use the repo default for Reasoning effort'));
      expect(effort()).toHaveValue('low');
      expect(effort()).toHaveFocus();
      await retype(user, maxTokens(), '0900');
      await user.click(button('Use the repo default for Max tokens'));
      expect(maxTokens()).toHaveValue('900');
      expect(save()).toBeDisabled();
    });

    it('leaves a max tokens that is no number for the server to refuse', async () => {
      const user = await openRow('Groq');
      await retype(user, maxTokens(), 'lots');
      const refusal = 'Groq Max tokens must be a whole number from 1 to 8000';
      mockPut.mockRejectedValue(new ApiError(422, refusal));
      await user.click(save());
      expect(mockPut.mock.calls[0][1]).toMatchObject({ value: { max_tokens: 'lots' } });
      expect(await screen.findByText(refusal)).toBeInTheDocument();
      expect(maxTokens()).toHaveValue('lots');
    });

    it('compares what differs when someone else saved first', async () => {
      const user = await openRow('Groq');
      await retype(user, maxTokens(), '1200');
      const theirs = { ...SETTINGS, model: 'their/model' };
      mockPut.mockImplementationOnce(async () => {
        groq = overridden(GROQ, theirs, { updated_at: SECOND });
        throw new ApiError(409, 'Changed', undefined, undefined, { current: { value: theirs, updated_at: SECOND } });
      });
      await user.click(save());
      const dialog = await screen.findByRole('dialog', { name: 'Groq changed while you were editing' });
      expect(within(dialog).getByText('Stored now').nextSibling).toHaveTextContent(/^Model: their\/model$/);
      expect(within(dialog).getByText('Yours').nextSibling).toHaveTextContent(/^Max tokens: 1200$/);
      await user.click(within(dialog).getByRole('button', { name: 'Keep editing' }));
      expect(maxTokens()).toHaveValue('1200');
    });

    it('restores an earlier version', async () => {
      const old = { ...SETTINGS, reasoning_effort: null };
      history = [{ id: 1, old: null, new: old, created_at: FIRST }];
      const user = await openRow('Groq');
      await user.click(await screen.findByRole('button', { name: /^Restore Reasoning effort: \(none\) from/ }));
      expect(mockPut).toHaveBeenCalledExactlyOnceWith(GROQ_URL, { value: old, expected_updated_at: null });
    });
  });
});
