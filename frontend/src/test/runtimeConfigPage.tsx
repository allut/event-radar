import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';

// Import `ApiError` and the mocks from this file, not from `api/client`: a test that
// loads the client before this mock is registered gets a second, real copy.
vi.mock('../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  adminApi: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
}));

import { adminApi, ApiError as ClientApiError } from '../api/client';
import { ROUTES } from '../constants/routes';
import { setAdminSignedInHint } from '../lib/adminAuth';
import AdminApp from '../routes/AdminApp';
import { renderWithProviders } from './utils';

/** A constant, because `export { ApiError }` comes out undefined once Vitest hoists the mock. */
export const ApiError = ClientApiError;
export const mockGet = vi.mocked(adminApi.get);
export const mockPost = vi.mocked(adminApi.post);
export const mockPut = vi.mocked(adminApi.put);
export const mockDelete = vi.mocked(adminApi.delete);

/** Two `updated_at` stamps, a day apart. */
export const FIRST = '2026-12-01T10:00:00.000001+00:00';
export const SECOND = '2026-12-02T10:00:00.000002+00:00';

export interface HistoryEntry { id: number; old: unknown; new: unknown; created_at: string }

/** The fields every tunable row shares while it has no override. */
export const AT_REPO_DEFAULT = {
  kind: 'tunable',
  state: 'repo_default',
  override: null as unknown,
  written_against: null as unknown,
  updated_at: null as string | null,
  warning: null as string | null,
};

export const GROQ_SETTINGS = { model: 'openai/gpt-oss-120b', max_tokens: 900, reasoning_effort: 'low' as string | null };

/** An LLM provider's row. */
export const GROQ = {
  ...AT_REPO_DEFAULT,
  area: 'llm',
  key: 'llm.provider.groq',
  label: 'Groq',
  type: 'llm_provider',
  fields: [
    { name: 'model', label: 'Model', required: true, choices: [] as string[] },
    { name: 'max_tokens', label: 'Max tokens', required: true, choices: [] },
    { name: 'reasoning_effort', label: 'Reasoning effort', required: false, choices: ['low', 'medium', 'high'] },
  ],
  value: GROQ_SETTINGS as unknown,
  default: GROQ_SETTINGS as unknown,
};

/** The row once an admin has saved `override`. */
export const overridden = <Row extends object>(row: Row, override: unknown, rest: Partial<Row> = {}): Row =>
  ({ ...row, state: 'override', value: override, override, updated_at: FIRST, ...rest });

/** Signs the admin in and answers the page's reads from `state`, which runs on
 * every request, so a test can change what the server holds before a refetch.
 * Call it in `beforeEach`. */
export function serveRuntimeConfig(
  state: () => { values: unknown[]; orphaned?: unknown[]; history?: HistoryEntry[] },
): void {
  for (const mock of [mockGet, mockPost, mockPut, mockDelete]) mock.mockReset();
  setAdminSignedInHint();
  mockGet.mockImplementation(async (path: string) => {
    const { values, orphaned = [], history = [] } = state();
    return path.endsWith('/history') ? { history } : { values, orphaned };
  });
}

export const renderRuntimeConfig = () =>
  renderWithProviders(<AdminApp />, { route: ROUTES.adminRuntimeConfig });

/** Opens the page and waits for the area's table. */
export async function openRuntimeConfig(table: string | RegExp) {
  const user = userEvent.setup();
  renderRuntimeConfig();
  await screen.findByRole('table', { name: table });
  return user;
}

/** Opens the page and clicks the button that expands one value's row. */
export async function openRuntimeRow(button: string | RegExp) {
  const user = userEvent.setup();
  renderRuntimeConfig();
  await user.click(await screen.findByRole('button', { name: button }));
  return user;
}
