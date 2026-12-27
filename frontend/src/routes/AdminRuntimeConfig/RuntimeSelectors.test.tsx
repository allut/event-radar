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

const KUMU_URL = '/admin/runtime-config/selectors.kumu';
const FIRST = '2026-12-01T10:00:00.000001+00:00';
const SECOND = '2026-12-02T10:00:00.000002+00:00';

const DEFAULT = { title: 'h2.title', card: 'li.item', image: 'img.cover' };
// The store returns an object's keys in its own order.
const stored = (changes: Partial<typeof DEFAULT> = {}) => {
  const { title, card, image } = { ...DEFAULT, ...changes };
  return { card, image, title };
};

const KUMU = {
  key: 'selectors.kumu',
  area: 'selectors',
  label: 'Kumu',
  kind: 'tunable',
  type: 'selectors',
  fields: [
    { name: 'title', label: 'Title', required: true, choices: [] },
    { name: 'card', label: 'Card', required: true, choices: [] },
    { name: 'image', label: 'Image', required: false, choices: [] },
  ],
  state: 'repo_default',
  value: DEFAULT as unknown,
  default: DEFAULT as unknown,
  override: null as unknown,
  written_against: null as unknown,
  updated_at: null as string | null,
};
type Row = typeof KUMU;

const overridden = (override: unknown, rest: Partial<Row> = {}): Row =>
  ({ ...KUMU, state: 'override', value: override, override, updated_at: FIRST, ...rest });

/** What the mocked server holds; a test changes it before a refetch. */
let row: Row;
let history: { id: number; old: unknown; new: unknown; created_at: string }[];

describe('Editing scrape selectors', () => {
  beforeEach(() => {
    for (const mock of [mockGet, mockPut]) mock.mockReset();
    setAdminSignedInHint();
    row = KUMU;
    history = [];
    mockGet.mockImplementation(async (path: string) =>
      path.endsWith('/history') ? { history } : { values: [row], orphaned: [] });
  });

  afterEach(() => localStorage.clear());

  async function openPage() {
    const user = userEvent.setup();
    renderWithProviders(<AdminApp />, { route: ROUTES.adminRuntimeConfig });
    await screen.findByRole('table', { name: 'Scrape selectors' });
    return user;
  }

  async function openRow() {
    const user = await openPage();
    await user.click(screen.getByRole('button', { name: 'Edit Kumu' }));
    return user;
  }

  const ledgerRow = () => screen.getByRole('row', { name: /selectors\.kumu/ });
  const field = (name: RegExp) => screen.getByRole('textbox', { name });
  const save = () => screen.getByRole('button', { name: 'Save' });

  it('counts the selectors at the repo default', async () => {
    await openPage();
    expect(within(ledgerRow()).getByText('3 selectors')).toBeInTheDocument();
  });

  it('lists only the selectors an override changes', async () => {
    row = overridden(stored({ title: 'h3.new', image: '' }));
    await openPage();
    const cell = within(ledgerRow()).getByText(/h3\.new/);
    expect(cell.textContent).toBe('Title: h3.new\nImage: (none)');
  });

  it('has a field for each selector and saves them as one value', async () => {
    const user = await openRow();
    expect(screen.getAllByRole('textbox').map((input) => (input as HTMLInputElement).value))
      .toEqual(['h2.title', 'li.item', 'img.cover']);
    expect(save()).toBeDisabled();

    await user.clear(field(/^Title/));
    await user.type(field(/^Title/), ' h3.new ');
    await user.clear(field(/^Image/));
    mockPut.mockImplementation(async () => { row = overridden(stored({ title: 'h3.new', image: '' })); });
    await user.click(save());

    expect(mockPut).toHaveBeenCalledExactlyOnceWith(KUMU_URL, {
      value: { title: 'h3.new', card: 'li.item', image: '' },
      expected_updated_at: null,
    });
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Saved: Kumu. A running scrape uses it from its next page.',
    );
    expect(field(/^Title/)).toHaveValue('h3.new');
    expect(save()).toBeDisabled();
  });

  it('shows the repo default under a changed selector and can go back to it', async () => {
    const user = await openRow();
    expect(screen.queryByText('h2.title')).not.toBeInTheDocument();
    await user.type(field(/^Title/), '.x');
    expect(field(/^Title/)).toHaveAccessibleDescription(/^Repo default: h2\.title/);
    await user.click(screen.getByRole('button', { name: 'Use the repo default for Title' }));
    expect(field(/^Title/)).toHaveValue('h2.title');
    expect(field(/^Title/)).toHaveFocus();
    expect(screen.queryByText('h2.title')).not.toBeInTheDocument();
    expect(save()).toBeDisabled();
  });

  it('says why the server refused a selector', async () => {
    const user = await openRow();
    await user.type(field(/^Title/), '>');
    mockPut.mockRejectedValue(new ApiError(422, 'Kumu Title is not a valid CSS selector'));
    await user.click(save());
    expect(await screen.findByText('Kumu Title is not a valid CSS selector')).toBeInTheDocument();
    expect(field(/^Title/)).toHaveValue('h2.title>');
    expect(screen.getByRole('group', { name: 'Kumu' })).toHaveAccessibleDescription(
      'Kumu Title is not a valid CSS selector',
    );
  });

  it('compares what differs when someone else saved first', async () => {
    const user = await openRow();
    await user.type(field(/^Title/), '.mine');
    const theirs = stored({ card: 'li.theirs' });
    mockPut.mockImplementationOnce(async () => {
      row = overridden(theirs, { updated_at: SECOND });
      throw new ApiError(409, 'Changed', undefined, undefined, { current: { value: theirs, updated_at: SECOND } });
    });
    await user.click(save());
    const dialog = await screen.findByRole('dialog', { name: 'Kumu changed while you were editing' });
    expect(within(dialog).getByText('Stored now').nextSibling).toHaveTextContent(/^Card: li\.theirs$/);
    expect(within(dialog).getByText('Yours').nextSibling).toHaveTextContent(/^Title: h2\.title\.mine$/);

    await user.click(within(dialog).getByRole('button', { name: 'Keep editing' }));
    expect(field(/^Title/)).toHaveValue('h2.title.mine');
    await user.click(save());
    expect(mockPut).toHaveBeenLastCalledWith(KUMU_URL, {
      value: { ...DEFAULT, title: 'h2.title.mine' },
      expected_updated_at: SECOND,
    });
  });

  it('restores an earlier version and marks the one that applies', async () => {
    row = overridden(stored({ title: 'h3.now' }));
    history = [
      { id: 2, old: stored({ title: 'h3.old' }), new: stored({ title: 'h3.now' }), created_at: SECOND },
      { id: 1, old: null, new: stored({ title: 'h3.old' }), created_at: FIRST },
    ];
    const user = await openRow();
    const table = await screen.findByRole('table', { name: 'History' });
    const [, now, old] = within(table).getAllByRole('row');
    expect(within(now).getByText('Title: h3.now')).toBeInTheDocument();
    expect(within(now).getByText('Current')).toBeInTheDocument();
    mockPut.mockResolvedValue(undefined);
    await user.click(within(old).getByRole('button', { name: /^Restore Title: h3\.old/ }));
    expect(mockPut).toHaveBeenCalledExactlyOnceWith(KUMU_URL, {
      value: stored({ title: 'h3.old' }),
      expected_updated_at: FIRST,
    });
  });

  describe('a stale override', () => {
    const stale = (override: unknown): Row =>
      overridden(override, { state: 'stale', written_against: stored({ title: 'h1.old' }) });

    it('compares only the selectors that differ', async () => {
      row = stale(stored({ title: 'h3.mine' }));
      const user = await openRow();
      const compared = screen.getByRole('group', { name: 'Stale override' });
      for (const [term, text] of [
        ['Default when it was written', 'Title: h1.old'],
        ['Repo default now', 'Title: h2.title'],
        ['Override (applies)', 'Title: h3.mine'],
      ]) {
        expect(within(compared).getByText(term).nextSibling?.textContent).toBe(text);
      }
      await user.click(screen.getByRole('button', { name: 'Start again from the new default' }));
      expect(field(/^Title/)).toHaveValue('h2.title');
      expect(field(/^Title/)).toHaveFocus();
    });

    it('offers only the new default when the override says the same in another order', async () => {
      row = stale(stored());
      await openRow();
      expect(screen.getByRole('button', { name: 'Use the new default' })).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Keep mine' })).not.toBeInTheDocument();
    });
  });

  it('opens an invalid override on what it holds, with the repo default for what it lacks', async () => {
    // As after a deploy that added the Image selector.
    row = { ...KUMU, state: 'invalid', override: { title: 'h3.mine', card: 'li.item' }, updated_at: FIRST };
    const user = await openRow();
    expect(within(ledgerRow()).getByText('3 selectors')).toBeInTheDocument();
    expect(field(/^Title/)).toHaveValue('h3.mine');
    expect(field(/^Image/)).toHaveValue('img.cover');
    // Saving it as it stands is what makes the admin's fix apply again.
    await user.click(save());
    expect(mockPut).toHaveBeenCalledExactlyOnceWith(KUMU_URL, {
      value: { ...DEFAULT, title: 'h3.mine' },
      expected_updated_at: FIRST,
    });
  });
});
