import { describe, it, expect, beforeEach } from 'vitest';
import { fireEvent, screen, within } from '@testing-library/react';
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

const DEDUP_URL = '/admin/runtime-config/prompts.dedup';

const lines = (...text: string[]) => text.join('\n');
const DEFAULT = lines('Same event?', 'one', 'two', 'three', 'four', 'five', 'Be strict.');
const MINE = DEFAULT.replace('Be strict.', 'Be lenient.');

const DEDUP = {
  ...AT_REPO_DEFAULT,
  key: 'prompts.dedup',
  area: 'prompts',
  label: 'Dedup prompt',
  type: 'long_text',
  fields: [],
  value: DEFAULT as unknown,
  default: DEFAULT as unknown,
};
type Row = typeof DEDUP;

/** What the mocked server holds; a test changes it before a refetch. */
let row: Row;
let history: HistoryEntry[];

describe('Editing LLM prompts', () => {
  beforeEach(() => {
    row = DEDUP;
    history = [];
    serveRuntimeConfig(() => ({ values: [row], history }));
  });

  const openPage = () => openRuntimeConfig('LLM prompts');
  const openRow = () => openRuntimeRow('Edit Dedup prompt');

  const ledgerRow = () => screen.getByRole('row', { name: /prompts\.dedup/ });
  const editor = () => screen.getByRole('textbox', { name: 'Dedup prompt' });
  const save = () => screen.getByRole('button', { name: 'Save' });
  /** userEvent reads "{" as a key, and types a prompt one character at a time. */
  const rewrite = (value: string) => fireEvent.change(editor(), { target: { value } });
  const diffLines = (within_: HTMLElement) =>
    within(within_).getAllByRole('listitem').map((item) => item.textContent);

  it('previews the first line, and how much an override changes', async () => {
    await openPage();
    expect(within(ledgerRow()).getByText('Same event?…')).toBeInTheDocument();
  });

  it('says how many lines an override changes', async () => {
    row = overridden(DEDUP, `${MINE}\nAnswer in JSON.`);
    await openPage();
    expect(within(ledgerRow()).getByText(/Same event\?…/).textContent).toBe('Same event?…\n2 lines added, 1 removed');
  });

  it('edits the prompt as long text and saves it', async () => {
    const user = await openRow();
    expect(editor().tagName).toBe('TEXTAREA');
    expect(editor()).toHaveValue(DEFAULT);
    expect(save()).toBeDisabled();
    rewrite(MINE);
    mockPut.mockImplementation(async () => { row = overridden(DEDUP, MINE); });
    await user.click(save());
    expect(mockPut).toHaveBeenCalledExactlyOnceWith(DEDUP_URL, { value: MINE, expected_updated_at: null });
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Saved: Dedup prompt. A running job uses it from its next item.',
    );
    expect(editor()).toHaveValue(MINE);
  });

  it('shows what the draft changes, line by line', async () => {
    await openRow();
    expect(screen.getByText('Same as the repo default.')).toBeInTheDocument();
    rewrite(MINE);
    const diff = screen.getByRole('group', { name: 'Changes from the repo default' });
    // A long unchanged run is folded, keeping the line on each side.
    expect(diffLines(diff)).toEqual([
      '  Same event?', '  ⋯ 4 lines unchanged', '  five', '− Be strict.', '+ Be lenient.',
    ]);
    rewrite(DEFAULT);
    expect(screen.getByText('Same as the repo default.')).toBeInTheDocument();
  });

  it('says why the server refused a prompt', async () => {
    const user = await openRow();
    rewrite('Same event? {title}');
    mockPut.mockRejectedValue(new ApiError(422, 'Dedup prompt must contain {title_a}'));
    await user.click(save());
    expect(await screen.findByText('Dedup prompt must contain {title_a}')).toBeInTheDocument();
    expect(editor()).toHaveAccessibleDescription('Dedup prompt must contain {title_a}');
    expect(editor()).toHaveValue('Same event? {title}');
  });

  it.each([
    ['an override', MINE.replace('two', '2'), '− 2', '+ two'],
    ['the repo default', null, '− Be strict.', '+ Be lenient.'],
  ])('compares the draft line by line with %s that someone else saved', async (_, theirs, removed, added) => {
    row = overridden(DEDUP, DEFAULT.replace('one', '1'));
    const user = await openRow();
    rewrite(MINE);
    mockPut.mockRejectedValue(
      new ApiError(409, 'Changed', undefined, undefined, { current: { value: theirs, updated_at: theirs && SECOND } }),
    );
    await user.click(save());
    const dialog = await screen.findByRole('dialog', { name: 'Dedup prompt changed while you were editing' });
    const changed = diffLines(within(dialog).getByRole('group', { name: 'Stored now against yours' }))
      .filter((line) => !line?.startsWith(' '));
    expect(changed).toEqual([removed, added]);
    expect(within(dialog).getByText(/Lines marked − are stored now, \+ are yours\./)).toBeInTheDocument();
  });

  it('sums up each version in the history', async () => {
    row = overridden(DEDUP, MINE);
    history = [
      { id: 3, old: DEFAULT, new: MINE, created_at: SECOND },
      { id: 2, old: null, new: `${DEFAULT}\nx\ny`, created_at: FIRST },
    ];
    const user = await openRow();
    const table = await screen.findByRole('table', { name: 'History' });
    expect(within(table).getByText('1 line added, 1 removed')).toBeInTheDocument();
    expect(within(table).getByText('Current')).toBeInTheDocument();
    mockPut.mockResolvedValue(undefined);
    await user.click(within(table).getByRole('button', { name: /^Restore 2 lines added/ }));
    expect(mockPut).toHaveBeenCalledExactlyOnceWith(DEDUP_URL, {
      value: `${DEFAULT}\nx\ny`, expected_updated_at: FIRST,
    });
  });

  it('shows what a deploy changed under a stale override', async () => {
    row = overridden(DEDUP, MINE, { state: 'stale', written_against: DEFAULT.replace('Same', 'Identical') });
    const user = await openRow();
    const stale = screen.getByRole('group', { name: 'Stale override' });
    const changed = diffLines(within(stale).getByRole('group', { name: 'What the new default changed' }));
    expect(changed.slice(0, 2)).toEqual(['− Identical event?', '+ Same event?']);
    // What the override changes is beside the editor.
    expect(screen.getByRole('group', { name: 'Changes from the repo default' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Start again from the new default' }));
    expect(editor()).toHaveValue(DEFAULT);
    expect(editor()).toHaveFocus();
  });
});
