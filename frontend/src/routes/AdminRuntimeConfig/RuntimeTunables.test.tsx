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
const mockDelete = vi.mocked(adminApi.delete);

const FIENTA_URL = '/admin/runtime-config/sources.fienta.enabled';
const GREETING_URL = '/admin/runtime-config/testing.greeting';
const FIRST = '2026-12-01T10:00:00.000001+00:00';
const SECOND = '2026-12-02T10:00:00.000002+00:00';

const FIENTA = {
  key: 'sources.fienta.enabled',
  area: 'sources',
  label: 'Fienta',
  kind: 'tunable',
  type: 'boolean',
  state: 'repo_default',
  value: true as unknown,
  default: true as unknown,
  override: null as unknown,
  written_against: null as unknown,
  updated_at: null as string | null,
};
type Row = typeof FIENTA;

const KUMU: Row = { ...FIENTA, key: 'sources.kumu.enabled', label: 'Kumu' };
const SWITCHED_OFF: Partial<Row> = { state: 'override', value: false, override: false, updated_at: FIRST };
const GREETING: Row = {
  ...FIENTA,
  key: 'testing.greeting',
  area: 'testing',
  label: 'Greeting',
  type: 'text',
  value: 'Tere',
  default: 'Tere',
};
const STALE_GREETING: Row = {
  ...GREETING,
  state: 'stale',
  value: 'Hei',
  override: 'Hei',
  written_against: 'Hello',
  updated_at: FIRST,
};

/** What the mocked server holds; a test changes it before a refetch. */
let values: Row[];
let history: { id: number; old: unknown; new: unknown; created_at: string }[];

describe('Editing tunable values', () => {
  beforeEach(() => {
    for (const mock of [mockGet, mockPut, mockDelete]) mock.mockReset();
    setAdminSignedInHint();
    values = [FIENTA, KUMU];
    history = [];
    mockGet.mockImplementation(async (path: string) =>
      path.endsWith('/history') ? { history } : { values, orphaned: [] });
  });

  afterEach(() => localStorage.clear());

  async function openPage() {
    const user = userEvent.setup();
    renderWithProviders(<AdminApp />, { route: ROUTES.adminRuntimeConfig });
    await screen.findByRole('table', { name: /Sources|testing/ });
    return user;
  }

  async function openRow(button: RegExp) {
    const user = await openPage();
    await user.click(screen.getByRole('button', { name: button }));
    return user;
  }

  const rowOf = (name: RegExp) => screen.getByRole('row', { name });
  const toggle = (name = 'Fienta') => screen.getByRole('button', { name });

  it('stamps a source at its default apart from one an admin switched off', async () => {
    values = [{ ...FIENTA, ...SWITCHED_OFF }, { ...KUMU, value: false, default: false }];
    await openPage();
    expect(within(rowOf(/sources\.fienta/)).getByText('Override')).toBeInTheDocument();
    expect(within(rowOf(/sources\.kumu/)).getByText('Repo default')).toBeInTheDocument();
    for (const name of ['Fienta', 'Kumu']) expect(toggle(name)).toHaveAttribute('aria-pressed', 'false');
  });

  it('stamps a stale and an invalid override', async () => {
    values = [
      { ...FIENTA, ...SWITCHED_OFF, state: 'stale' },
      { ...KUMU, state: 'invalid', override: 'off', updated_at: FIRST },
    ];
    await openPage();
    expect(within(rowOf(/sources\.fienta/)).getByText('Stale override')).toBeInTheDocument();
    expect(within(rowOf(/sources\.kumu/)).getByText('Invalid override')).toBeInTheDocument();
    // The repo default applies while the override is invalid.
    expect(toggle('Kumu')).toHaveAttribute('aria-pressed', 'true');
  });

  it('saves a switch on click, with no code', async () => {
    const user = await openPage();
    mockPut.mockImplementation(async () => { values = [{ ...FIENTA, ...SWITCHED_OFF }, KUMU]; });
    await user.click(toggle());
    expect(mockPut).toHaveBeenCalledExactlyOnceWith(FIENTA_URL, { value: false, expected_updated_at: null });
    expect(await screen.findByRole('status')).toHaveTextContent('Switched off: Fienta.');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(toggle()).toHaveAttribute('aria-pressed', 'false');
    expect(within(rowOf(/sources\.fienta/)).getByText('Override')).toBeInTheDocument();
  });

  it('says so when a switch could not be saved', async () => {
    const user = await openPage();
    mockPut.mockRejectedValue(new ApiError(500, 'The change wasn’t saved; see server logs.'));
    await user.click(toggle());
    expect(await screen.findByRole('alert')).toHaveTextContent('The change wasn’t saved; see server logs.');
    expect(toggle()).toHaveAttribute('aria-pressed', 'true');
    expect(toggle()).toBeEnabled();
  });

  it('shows the repo default and offers Reset to default only over an override', async () => {
    values = [{ ...FIENTA, ...SWITCHED_OFF }, KUMU];
    const user = await openRow(/Details.*Kumu/);
    expect(screen.getByText('On by default. No admin has changed it.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Reset to default' })).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Details.*Fienta/ }));
    expect(screen.getByText(/^Switched off by an admin .*\. Repo default: on\.$/)).toBeInTheDocument();
    mockDelete.mockImplementation(async () => { values = [FIENTA, KUMU]; });
    await user.click(screen.getByRole('button', { name: 'Reset to default' }));
    expect(mockDelete).toHaveBeenCalledExactlyOnceWith(FIENTA_URL, { expected_updated_at: FIRST });
    expect(await screen.findByRole('status')).toHaveTextContent('Reset to default: Fienta.');
    expect(toggle()).toHaveAttribute('aria-pressed', 'true');
  });

  it('lists a reset in the history as the repo default', async () => {
    values = [{ ...FIENTA, ...SWITCHED_OFF }, KUMU];
    history = [
      { id: 2, old: null, new: false, created_at: FIRST },
      { id: 1, old: false, new: null, created_at: FIRST },
    ];
    await openRow(/Details.*Fienta/);
    const table = await screen.findByRole('table', { name: 'History' });
    const [, saved, reset] = within(table).getAllByRole('row');
    expect(within(saved).getByText('Off')).toBeInTheDocument();
    expect(within(reset).getByText('Reset')).toBeInTheDocument();
    expect(within(reset).getByText('Repo default')).toBeInTheDocument();
  });

  describe('a switch someone else changed first', () => {
    async function clickAgainst(current: { value: unknown; updated_at: string | null }) {
      const user = await openPage();
      mockPut.mockRejectedValueOnce(new ApiError(409, 'Changed', undefined, undefined, { current }));
      await user.click(toggle());
      return user;
    }

    it('has nothing to ask when they set it the same way', async () => {
      await clickAgainst({ value: false, updated_at: SECOND });
      expect(await screen.findByRole('status')).toHaveTextContent('Switched off: Fienta.');
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });

    it('offers theirs or mine, with nothing to keep editing', async () => {
      values = [{ ...FIENTA, ...SWITCHED_OFF, value: true, default: false, override: true }, KUMU];
      const user = await clickAgainst({ value: true, updated_at: SECOND });
      const dialog = await screen.findByRole('dialog', { name: 'Fienta changed while you were editing' });
      expect(within(dialog).queryByRole('button', { name: 'Keep editing' })).not.toBeInTheDocument();
      await user.click(within(dialog).getByRole('button', { name: 'Save mine over theirs' }));
      expect(mockPut).toHaveBeenLastCalledWith(FIENTA_URL, { value: false, expected_updated_at: SECOND });
    });
  });

  describe('a stale override', () => {
    beforeEach(() => { values = [STALE_GREETING]; });

    it('shows the old default, the new default and the override', async () => {
      await openRow(/Edit Greeting/);
      expect(screen.getByText(/^The repo default changed in a deploy after this override was written/)).toBeInTheDocument();
      const compared = screen.getByRole('group', { name: 'Stale override' });
      for (const [term, text] of [
        ['Default when it was written', 'Hello'],
        ['Repo default now', 'Tere'],
        ['Override (applies)', 'Hei'],
      ]) {
        expect(within(compared).getByText(term).nextSibling).toHaveTextContent(text);
      }
    });

    it('Keep mine saves the override against the new default', async () => {
      const user = await openRow(/Edit Greeting/);
      mockPut.mockImplementation(async () => { values = [{ ...STALE_GREETING, state: 'override', updated_at: SECOND }]; });
      await user.click(screen.getByRole('button', { name: 'Keep mine' }));
      expect(mockPut).toHaveBeenCalledExactlyOnceWith(GREETING_URL, { value: 'Hei', expected_updated_at: FIRST });
      expect(await screen.findByRole('status')).toHaveTextContent('Saved: Greeting.');
      expect(screen.queryByRole('button', { name: 'Keep mine' })).not.toBeInTheDocument();
    });

    it('Use the new default resets it', async () => {
      const user = await openRow(/Edit Greeting/);
      mockDelete.mockImplementation(async () => { values = [GREETING]; });
      await user.click(screen.getByRole('button', { name: 'Use the new default' }));
      expect(mockDelete).toHaveBeenCalledExactlyOnceWith(GREETING_URL, { expected_updated_at: FIRST });
      expect(await screen.findByRole('status')).toHaveTextContent('Reset to default: Greeting.');
      expect(screen.getByRole('textbox', { name: 'Greeting' })).toHaveValue('Tere');
    });

    it('Start again opens the editor on the new default and saves the edit', async () => {
      const user = await openRow(/Edit Greeting/);
      const field = screen.getByRole('textbox', { name: 'Greeting' });
      expect(field).toHaveValue('Hei');
      await user.click(screen.getByRole('button', { name: 'Start again from the new default' }));
      expect(field).toHaveValue('Tere');
      expect(field).toHaveFocus();
      expect(mockPut).not.toHaveBeenCalled();
      await user.type(field, '!');
      await user.click(screen.getByRole('button', { name: 'Save' }));
      expect(mockPut).toHaveBeenCalledExactlyOnceWith(GREETING_URL, { value: 'Tere!', expected_updated_at: FIRST });
    });

    it('offers only the new default when it is what the override already says', async () => {
      // Always so for a switch: its default flipped to the admin's choice.
      values = [{ ...FIENTA, ...SWITCHED_OFF, state: 'stale', default: false, written_against: true }];
      await openRow(/Details.*Fienta/);
      expect(screen.getByRole('button', { name: 'Use the new default' })).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Keep mine' })).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /^Start again/ })).not.toBeInTheDocument();
    });
  });

  it('holds the editor still while a save is on its way', async () => {
    values = [GREETING];
    const user = await openRow(/Edit Greeting/);
    const field = screen.getByRole('textbox', { name: 'Greeting' });
    await user.type(field, '!');
    mockPut.mockReturnValue(new Promise(() => {}));
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await user.type(field, '?');
    expect(field).toHaveValue('Tere!');
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
  });

  it('drops a refusal once another write lands', async () => {
    values = [{ ...GREETING, state: 'override', value: 'Hei', override: 'Hei', updated_at: FIRST }];
    const user = await openRow(/Edit Greeting/);
    await user.type(screen.getByRole('textbox', { name: 'Greeting' }), '!');
    mockPut.mockRejectedValue(new ApiError(422, 'Greeting must be polite'));
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('Greeting must be polite')).toBeInTheDocument();
    mockDelete.mockImplementation(async () => { values = [GREETING]; });
    await user.click(screen.getByRole('button', { name: 'Reset to default' }));
    await screen.findByRole('status');
    expect(screen.queryByText('Greeting must be polite')).not.toBeInTheDocument();
  });

  it('starts a tunable text at its repo default', async () => {
    values = [GREETING];
    await openRow(/Edit Greeting/);
    expect(screen.getByRole('textbox', { name: 'Greeting' })).toHaveValue('Tere');
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
  });
});
