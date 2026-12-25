import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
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

const NAME_URL = '/admin/runtime-config/operator.name';
const FIRST = '2026-12-01T10:00:00.000001+00:00';
const SECOND = '2026-12-02T10:00:00.000002+00:00';

interface Stored { value: string | null; updated_at: string | null }

function valueRow(key: string, label: string, { value, updated_at }: Stored) {
  return {
    key,
    area: 'operator',
    label,
    kind: 'private',
    type: 'text',
    state: value === null ? 'not_supplied' : 'supplied',
    value,
    default: null,
    override: value,
    written_against: null,
    updated_at,
  };
}

/** What the mocked server holds; a test changes it before a refetch. */
let stored: Stored;
let history: { id: number; old: string | null; new: string | null; created_at: string }[];
let orphaned: { key: string; override: unknown; updated_at: string }[];

const supplied = (value: string, updated_at = FIRST): Stored => ({ value, updated_at });
const NOT_SUPPLIED: Stored = { value: null, updated_at: null };

describe('Editing Operator details', () => {
  beforeEach(() => {
    for (const mock of [mockGet, mockPut, mockDelete]) mock.mockReset();
    setAdminSignedInHint();
    stored = NOT_SUPPLIED;
    history = [];
    orphaned = [];
    mockGet.mockImplementation(async (path: string) => {
      if (path.endsWith('/history')) return { history };
      return {
        values: [
          valueRow('operator.name', 'Registered name', stored),
          valueRow('operator.registry_code', 'Registry code', NOT_SUPPLIED),
        ],
        orphaned,
      };
    });
  });

  afterEach(() => localStorage.clear());

  /** Opens the page with one value's row expanded. */
  async function openRow(label = 'Registered name') {
    const user = userEvent.setup();
    renderWithProviders(<AdminApp />, { route: ROUTES.adminRuntimeConfig });
    await user.click(await screen.findByRole('button', { name: `Edit ${label}` }));
    return { user, field: screen.getByRole('textbox', { name: label }) };
  }

  async function confirmWithCode(user: ReturnType<typeof userEvent.setup>, code = '123456') {
    const dialog = await screen.findByRole('dialog', { name: 'Confirm with your authenticator' });
    const input = within(dialog).getByRole('textbox', { name: 'Authenticator code' });
    expect(input).toHaveFocus();
    await user.type(input, code);
    await user.click(within(dialog).getByRole('button', { name: 'Confirm' }));
  }

  it('opens in place, naming where the field shows', async () => {
    const { user } = await openRow();
    expect(screen.getByText(/Shown on: Privacy notice, Organizer terms/)).toBeInTheDocument();
    expect(await screen.findByText('No changes yet.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Clear' })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Close Registered name' }));
    expect(screen.queryByRole('textbox', { name: 'Registered name' })).not.toBeInTheDocument();
  });

  it('saves only after a code, and says when the change applies', async () => {
    const { user, field } = await openRow();
    await user.type(field, ' Näide OÜ ');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(mockPut).not.toHaveBeenCalled();

    mockPut.mockImplementation(async () => { stored = supplied('Näide OÜ'); });
    await confirmWithCode(user);
    expect(mockPut).toHaveBeenCalledExactlyOnceWith(NAME_URL, {
      value: 'Näide OÜ',
      expected_updated_at: null,
      totp_code: '123456',
    });
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Saved: Registered name. Emails and invoices use the new value now; the website after the next production build.',
    );
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(field).toHaveValue('Näide OÜ');
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
  });

  it('keeps the prompt open on a rejected code', async () => {
    const { user, field } = await openRow();
    await user.type(field, 'Näide OÜ');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    mockPut.mockRejectedValue(new ApiError(403, 'That code didn’t match.'));
    await confirmWithCode(user);
    const dialog = screen.getByRole('dialog');
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('That code didn’t match.');
    // Emptied, ready for the next code.
    expect(within(dialog).getByRole('textbox', { name: 'Authenticator code' })).toHaveValue('');

    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(field).toHaveValue('Näide OÜ');
  });

  it('shows a value the server refuses beside the field', async () => {
    const { user, field } = await openRow();
    await user.type(field, 'Näide OÜ');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    mockPut.mockRejectedValue(new ApiError(422, 'Registered name must be text'));
    await confirmWithCode(user);
    expect(await screen.findByText('Registered name must be text')).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(field).toBeInvalid();
    await user.type(field, '!');
    expect(field).toBeValid();
  });

  it('refuses a malformed registry code before asking for a TOTP code', async () => {
    const { user, field } = await openRow('Registry code');
    await user.type(field, '1234');
    expect(field).toBeInvalid();
    expect(screen.getByText('Must be 8 digits.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
    await user.type(field, '5678');
    expect(field).toBeValid();
    expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled();
  });

  it('discards an unsaved change', async () => {
    stored = supplied('Näide OÜ');
    const { user, field } = await openRow();
    expect(screen.queryByRole('button', { name: 'Discard changes' })).not.toBeInTheDocument();
    await user.type(field, ' AS');
    await user.click(screen.getByRole('button', { name: 'Discard changes' }));
    expect(field).toHaveValue('Näide OÜ');
  });

  it('cannot save an emptied field; Clear is the way', async () => {
    stored = supplied('Näide OÜ');
    const { user, field } = await openRow();
    await user.clear(field);
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();

    await user.click(screen.getByRole('button', { name: 'Clear' }));
    mockDelete.mockImplementation(async () => { stored = NOT_SUPPLIED; });
    await confirmWithCode(user);
    expect(mockDelete).toHaveBeenCalledExactlyOnceWith(NAME_URL, {
      expected_updated_at: FIRST,
      totp_code: '123456',
    });
    expect(await screen.findByRole('status')).toHaveTextContent('Cleared: Registered name.');
    expect(screen.queryByRole('button', { name: 'Clear' })).not.toBeInTheDocument();
    expect(field).toHaveValue('');
  });

  it('restores an old value as an ordinary save', async () => {
    stored = supplied('Teine OÜ', SECOND);
    history = [
      { id: 3, old: null, new: 'Teine OÜ', created_at: SECOND },
      { id: 2, old: 'Näide OÜ', new: null, created_at: FIRST },
      { id: 1, old: null, new: 'Näide OÜ', created_at: FIRST },
      { id: 0, old: null, new: 'Teine OÜ', created_at: FIRST },
    ];
    const { user } = await openRow();
    const table = await screen.findByRole('table', { name: 'History' });
    const [, current, cleared, old, sameValue] = within(table).getAllByRole('row');
    expect(within(current).getByText('Current')).toBeInTheDocument();
    expect(within(current).queryByRole('button')).not.toBeInTheDocument();
    // An older row that set today's value: neither current nor worth restoring.
    expect(within(sameValue).queryByText('Current')).not.toBeInTheDocument();
    expect(within(sameValue).queryByRole('button')).not.toBeInTheDocument();
    expect(within(cleared).getByText('Cleared')).toBeInTheDocument();
    expect(within(cleared).getByRole('button', { name: /^Restore/ })).toBeInTheDocument();

    await user.click(within(old).getByRole('button', { name: /^Restore Näide OÜ/ }));
    mockPut.mockImplementation(async () => { stored = supplied('Näide OÜ'); });
    await confirmWithCode(user);
    expect(mockPut).toHaveBeenCalledExactlyOnceWith(NAME_URL, {
      value: 'Näide OÜ',
      expected_updated_at: SECOND,
      totp_code: '123456',
    });
    expect(await screen.findByRole('status')).toHaveTextContent('Restored: Registered name.');
    expect(screen.getByRole('textbox', { name: 'Registered name' })).toHaveValue('Näide OÜ');
  });

  it('keeps the version a draft started from when the listing refetches', async () => {
    stored = supplied('Näide OÜ');
    const { user, field } = await openRow();
    await user.type(field, ' AS');
    stored = supplied('Teine OÜ', SECOND);
    window.dispatchEvent(new Event('visibilitychange'));
    await waitFor(() => expect(screen.getByRole('row', { name: /operator\.name/ })).toHaveTextContent('Teine OÜ'));
    expect(field).toHaveValue('Näide OÜ AS');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await confirmWithCode(user);
    expect(mockPut).toHaveBeenCalledWith(NAME_URL, expect.objectContaining({ expected_updated_at: FIRST }));
  });

  describe('when someone else saved first', () => {
    async function openConflict() {
      stored = supplied('Näide OÜ');
      const { user, field } = await openRow();
      await user.clear(field);
      await user.type(field, 'Minu OÜ');
      await user.click(screen.getByRole('button', { name: 'Save' }));
      mockPut.mockImplementationOnce(async () => {
        stored = supplied('Teine OÜ', SECOND);
        throw new ApiError(409, 'Registered name changed while you were editing.', undefined, undefined, {
          current: stored,
        });
      });
      await confirmWithCode(user);
      const dialog = await screen.findByRole('dialog', { name: 'Registered name changed while you were editing' });
      return { user, field, dialog };
    }

    it('shows their value against mine', async () => {
      const { dialog } = await openConflict();
      expect(within(dialog).getByText('Teine OÜ')).toBeInTheDocument();
      expect(within(dialog).getByText('Minu OÜ')).toBeInTheDocument();
    });

    it('keeps theirs and drops mine', async () => {
      const { user, field, dialog } = await openConflict();
      await user.click(within(dialog).getByRole('button', { name: 'Keep theirs, drop mine' }));
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      await waitFor(() => expect(field).toHaveValue('Teine OÜ'));
      expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
      expect(mockPut).toHaveBeenCalledTimes(1);
    });

    it('keeps editing mine, now against their version', async () => {
      const { user, field, dialog } = await openConflict();
      await user.click(within(dialog).getByRole('button', { name: 'Keep editing' }));
      expect(field).toHaveValue('Minu OÜ');
      await user.click(screen.getByRole('button', { name: 'Save' }));
      await confirmWithCode(user);
      expect(mockPut).toHaveBeenLastCalledWith(NAME_URL, expect.objectContaining({
        value: 'Minu OÜ',
        expected_updated_at: SECOND,
      }));
    });

    it('saves mine over theirs with a new code', async () => {
      const { user, dialog } = await openConflict();
      await user.click(within(dialog).getByRole('button', { name: 'Save mine over theirs' }));
      expect(mockPut).toHaveBeenCalledTimes(1);
      await confirmWithCode(user, '654321');
      expect(mockPut).toHaveBeenLastCalledWith(NAME_URL, {
        value: 'Minu OÜ',
        expected_updated_at: SECOND,
        totp_code: '654321',
      });
    });
  });

  it('restoring a cleared state reports it as cleared', async () => {
    stored = supplied('Teine OÜ', SECOND);
    history = [
      { id: 2, old: null, new: 'Teine OÜ', created_at: SECOND },
      { id: 1, old: 'Näide OÜ', new: null, created_at: FIRST },
    ];
    const { user } = await openRow();
    await user.click(await screen.findByRole('button', { name: /^Restore — not supplied —/ }));
    await confirmWithCode(user);
    expect(mockDelete).toHaveBeenCalledTimes(1);
    expect(await screen.findByRole('status')).toHaveTextContent(/^Cleared: Registered name\./);
  });

  it('has nothing to ask when someone else already cleared the value', async () => {
    stored = supplied('Näide OÜ');
    const { user } = await openRow();
    await user.click(screen.getByRole('button', { name: 'Clear' }));
    mockDelete.mockImplementationOnce(async () => {
      stored = NOT_SUPPLIED;
      throw new ApiError(409, 'Changed', undefined, undefined, { current: stored });
    });
    await confirmWithCode(user);
    expect(await screen.findByRole('status')).toHaveTextContent(/^Cleared: Registered name\./);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it.each(['Restore', 'Clear'])('Keep editing after a conflicting %s keeps the draft', async (action) => {
    stored = supplied('Näide OÜ');
    history = [
      { id: 2, old: 'Vana OÜ', new: 'Näide OÜ', created_at: FIRST },
      { id: 1, old: null, new: 'Vana OÜ', created_at: FIRST },
    ];
    const { user, field } = await openRow();
    await user.clear(field);
    await user.type(field, 'Minu OÜ');
    await user.click(await screen.findByRole('button', { name: action === 'Clear' ? 'Clear' : /^Restore Vana OÜ/ }));
    (action === 'Clear' ? mockDelete : mockPut).mockImplementationOnce(async () => {
      stored = supplied('Teine OÜ', SECOND);
      throw new ApiError(409, 'Changed', undefined, undefined, { current: stored });
    });
    await confirmWithCode(user);
    await user.click(await screen.findByRole('button', { name: 'Keep editing' }));
    expect(field).toHaveValue('Minu OÜ');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await confirmWithCode(user);
    expect(mockPut).toHaveBeenLastCalledWith(NAME_URL, expect.objectContaining({
      value: 'Minu OÜ',
      expected_updated_at: SECOND,
    }));
  });

  it('deletes an orphaned override without a code', async () => {
    orphaned = [{ key: 'retired.thing', override: { a: 1 }, updated_at: FIRST }];
    const user = userEvent.setup();
    renderWithProviders(<AdminApp />, { route: ROUTES.adminRuntimeConfig });
    mockDelete.mockImplementation(async () => { orphaned = []; });
    await user.click(await screen.findByRole('button', { name: 'Delete retired.thing' }));
    expect(mockDelete).toHaveBeenCalledExactlyOnceWith('/admin/runtime-config/retired.thing', {
      expected_updated_at: FIRST,
    });
    expect(await screen.findByRole('status')).toHaveTextContent('Deleted the orphaned override retired.thing.');
    expect(screen.queryByRole('table', { name: 'Orphaned overrides' })).not.toBeInTheDocument();
  });

  it('reports an orphaned override that could not be deleted', async () => {
    orphaned = [{ key: 'retired.thing', override: { a: 1 }, updated_at: FIRST }];
    const user = userEvent.setup();
    renderWithProviders(<AdminApp />, { route: ROUTES.adminRuntimeConfig });
    mockDelete.mockRejectedValue(new ApiError(404, 'There is no stored value to remove.'));
    await user.click(await screen.findByRole('button', { name: 'Delete retired.thing' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('There is no stored value to remove.');
  });
});
