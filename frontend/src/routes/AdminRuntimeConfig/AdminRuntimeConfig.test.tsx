import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { screen, within } from '@testing-library/react';
import AdminApp from '../AdminApp';
import { ROUTES } from '../../constants/routes';
import { setAdminSignedInHint } from '../../lib/adminAuth';
import { renderWithProviders } from '../../test/utils';

vi.mock('../../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/client')>()),
  adminApi: { get: vi.fn(), post: vi.fn() },
}));

import { adminApi } from '../../api/client';
const mockGet = vi.mocked(adminApi.get);

function value(overrides: Record<string, unknown> = {}) {
  return {
    key: 'operator.name',
    area: 'operator',
    label: 'Registered name',
    kind: 'private',
    type: 'text',
    state: 'not_supplied',
    value: null,
    default: null,
    override: null,
    written_against: null,
    updated_at: null,
    ...overrides,
  };
}

function listing(values: unknown[], orphaned: unknown[] = []) {
  mockGet.mockResolvedValue({ values, orphaned });
}

const row = (name: RegExp) => screen.findByRole('row', { name });

describe('Runtime config page', () => {
  beforeEach(() => {
    mockGet.mockReset();
    setAdminSignedInHint();
  });

  afterEach(() => localStorage.clear());

  const open = () => renderWithProviders(<AdminApp />, { route: ROUTES.adminRuntimeConfig });

  it('is the last item of the admin nav', async () => {
    listing([value()]);
    open();
    expect(await screen.findByRole('heading', { level: 1, name: 'Runtime config' })).toBeInTheDocument();
    const links = within(screen.getByRole('navigation', { name: 'Admin' })).getAllByRole('link');
    expect(links[links.length - 1]).toHaveTextContent('Runtime config');
  });

  it('stamps each Operator details row Supplied or Not supplied', async () => {
    listing([
      value({ state: 'supplied', value: 'Näide OÜ', override: 'Näide OÜ', updated_at: '2026-12-01T10:00:00+00:00' }),
      value({ key: 'operator.seat', label: 'Seat' }),
    ]);
    open();
    const table = await screen.findByRole('table', { name: 'Operator details' });
    const [, name, seat] = within(table).getAllByRole('row');
    expect(name).toHaveTextContent('operator.name');
    expect(within(name).getByText('Supplied')).toBeInTheDocument();
    expect(within(name).getByText('Näide OÜ')).toBeInTheDocument();
    expect(within(seat).getByText('Not supplied')).toBeInTheDocument();
    expect(within(seat).getByText('— not supplied —')).toBeInTheDocument();
  });

  it('shows an invalid private value as not supplied', async () => {
    listing([value({ state: 'invalid', override: '' })]);
    open();
    const name = await row(/operator\.name/);
    expect(within(name).getByText('Invalid override')).toBeInTheDocument();
    expect(within(name).getByText('— not supplied —')).toBeInTheDocument();
  });

  it('shows the value that applies for a tunable in an area it has no label for', async () => {
    listing([value({ key: 'testing.on', area: 'testing', label: 'Switch', kind: 'tunable', type: 'boolean', state: 'stale', value: false, default: true })]);
    open();
    const switchRow = await row(/testing\.on/);
    expect(within(switchRow).getByText('Stale override')).toBeInTheDocument();
    expect(within(switchRow).getByText('Off')).toBeInTheDocument();
    expect(screen.getByRole('table', { name: 'testing' })).toBeInTheDocument();
  });

  it('tallies values by state', async () => {
    listing(
      [value({ state: 'supplied', value: 'Näide OÜ' }), value({ key: 'operator.seat' }), value({ key: 'operator.vat_number' })],
      [{ key: 'retired.thing', override: { a: 1 }, updated_at: '2026-12-01T10:00:00+00:00' }],
    );
    open();
    const tally = await screen.findByRole('list', { name: 'Values by state' });
    expect(within(tally).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      '1 supplied',
      '1 orphaned',
      '2 not supplied',
      '0 at repo default',
    ]);
  });

  it('lists orphaned overrides in their own table, only when there are any', async () => {
    listing([value()], [{ key: 'retired.thing', override: { a: 1 }, updated_at: '2026-12-01T10:00:00+00:00' }]);
    const { unmount } = open();
    const table = await screen.findByRole('table', { name: 'Orphaned overrides' });
    const orphan = within(table).getByRole('row', { name: /retired\.thing/ });
    expect(within(orphan).getByText('Orphaned')).toBeInTheDocument();
    expect(within(orphan).getByText('{"a":1}')).toBeInTheDocument();
    unmount();

    listing([value()]);
    open();
    await screen.findByRole('table', { name: 'Operator details' });
    expect(screen.queryByRole('table', { name: 'Orphaned overrides' })).not.toBeInTheDocument();
  });

  it('shows an orphaned null as stored, not as a missing private value', async () => {
    listing([], [{ key: 'retired.thing', override: null, updated_at: '2026-12-01T10:00:00+00:00' }]);
    open();
    expect(within(await row(/retired\.thing/)).getByText('null')).toBeInTheDocument();
  });

  it('says so when the listing fails to load', async () => {
    mockGet.mockRejectedValue(new Error('down'));
    open();
    expect(await screen.findByText('Couldn’t load runtime config.')).toBeInTheDocument();
  });
});
