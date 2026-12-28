import { describe, it, expect, beforeEach } from 'vitest';
import { screen, within } from '@testing-library/react';
import { ApiError, AT_REPO_DEFAULT, mockPost, mockPut, openRuntimeRow, serveRuntimeConfig } from '../../test/runtimeConfigPage';

const field = (name: string, label: string) => ({ name, label, required: true, choices: [] });
const source = (slug: string, label: string, value: Record<string, string>) => ({
  ...AT_REPO_DEFAULT,
  key: `selectors.${slug}`,
  area: 'selectors',
  label,
  type: 'selectors',
  fields: Object.keys(value).map((name) => field(name, `${name} selector`)),
  value: value as unknown,
  default: value as unknown,
});
const KUMU = source('kumu', 'Kumu', { card: 'li.item', date: '.date' });
const FIENTA = source('fienta', 'Fienta', { description: '.text' });

const page = (slug: string) => ({
  title: `Concert ${slug}`,
  date: '2027-01-06T18:00:00+02:00' as string | null,
  venue: 'Kumu Art Museum',
  image: `https://kumu.ekm.ee/${slug}.jpg`,
  link: `https://kumu.ekm.ee/en/${slug}/`,
});
type Fields = Record<string, string | null>;
interface Card {
  label: string; stored: Fields | null; draft: Fields | null; changed: string[]; missing: string[]; newly_missing: string[];
}
const card = (slug: string, changes: Partial<Card> = {}): Card => ({
  label: `Concert ${slug}`, stored: page(slug), draft: page(slug), changed: [], missing: [], newly_missing: [], ...changes,
});
const NO_DATE = { missing: ['date'], newly_missing: ['date'], changed: ['date'] };
const result = (cards: Card[], rest = {}) => ({
  cards: cards.map((one, id) => ({ ...one, id })),
  verdict: 'pass',
  stored_count: cards.filter((c) => c.stored).length,
  draft_count: cards.filter((c) => c.draft).length,
  empty_fields: [] as string[],
  detail_error: null as string | null,
  ...rest,
});

describe('Trying draft selectors', () => {
  beforeEach(() => serveRuntimeConfig(() => ({ values: [KUMU, FIENTA] })));

  const slot = () => within(screen.getByRole('region', { name: 'Try draft' }));
  const status = async () => (await slot().findByRole('status')).textContent;
  const row = (name: RegExp) => slot().getByRole('row', { name });
  const cells = (tr: HTMLElement) => within(tr).getAllByRole('cell').map((cell) => cell.textContent);
  /** The open or closed line of a card, or of a group of them. */
  const line = (text: string) =>
    slot().getAllByText(text).map((found) => found.closest('summary')).find(Boolean) as HTMLElement;

  async function tryDraft(response: unknown, label = 'Kumu') {
    mockPost.mockResolvedValue(response);
    const user = await openRuntimeRow(`Edit ${label}`);
    await user.click(slot().getByRole('button', { name: 'Try draft' }));
    return user;
  }

  it('sends the unsaved form and says what the draft finds', async () => {
    mockPost.mockResolvedValue(result([card('one'), card('two')]));
    const user = await openRuntimeRow('Edit Kumu');
    const date = screen.getByRole('textbox', { name: /date selector/ });
    await user.clear(date);
    await user.type(date, '.new-date');
    await user.click(slot().getByRole('button', { name: 'Try draft' }));
    expect(mockPost).toHaveBeenCalledExactlyOnceWith('/admin/runtime-config/selectors.kumu/dry-run', {
      value: { card: 'li.item', date: '.new-date' },
    });
    expect(await status()).toBe('PassEvery field is there on all 2 cards.');
    expect(mockPut).not.toHaveBeenCalled();
    await user.type(date, 'x');
    expect(slot().getByText('You’ve edited the draft since this run.')).toBeInTheDocument();
  });

  it('counts the cards each field is found on, for both', async () => {
    await tryDraft(result([card('one'), card('two', { draft: { ...page('two'), date: null }, ...NO_DATE })], { verdict: 'warning' }));
    expect(await status()).toBe('Warning1 card misses a field that the stored selectors find.');
    expect(cells(row(/^Cards /))).toEqual(['2', '2']);
    expect(cells(row(/^Date 2/))).toEqual(['2', '1']);
  });

  it('shows the first card open, stored beside draft, changed fields first', async () => {
    const both = { description: 'About it.' };
    await tryDraft(result([
      card('one', { stored: { ...page('one'), ...both }, draft: { ...page('one'), ...both, date: null }, ...NO_DATE }),
    ], { verdict: 'fail', empty_fields: ['date'] }));
    expect(await status()).toBe('FailsNo card has a date. An ingest would drop them all.');
    expect(line('Concert one').closest('details')).toHaveAttribute('open');
    expect(line('Concert one')).toHaveTextContent('Differs');
    expect(line('Concert one')).toHaveTextContent('No date');
    const table = within(line('Concert one').closest('details') as HTMLElement).getAllByRole('row');
    expect(within(table[1]).getByRole('rowheader')).toHaveTextContent('Date');
    expect(cells(table[1])).toEqual(['Wed, 6 Jan 2027, 18:00', '(none)']);
    expect(cells(row(/^Description /))).toEqual(['About it.', 'About it.']);
  });

  it('groups the other cards by what happened to them', async () => {
    const lost = { draft: null };
    await tryDraft(result([
      card('one'), card('two'), card('three'), card('four', lost), card('five', lost),
      card('six', { draft: { ...page('six'), venue: 'Elsewhere' }, changed: ['venue'] }),
    ], { verdict: 'warning' }));
    expect(await status()).toBe('WarningYour draft finds 4 cards, 2 fewer than the stored selectors.');
    const groups = slot().getAllByText('2 more cards').map((text) => text.closest('summary')?.textContent);
    expect(groups).toEqual(['Lost2 more cardsOnly the stored selectors find themShowHide', 'Same2 more cardsSame in bothShowHide']);
    // A group of one is that card.
    expect(line('Concert six')).toHaveTextContent('Changed: venue');
    const three = within(slot().getAllByText('2 more cards')[1].closest('details') as HTMLElement);
    expect(three.getAllByText('Concert three').length).toBeGreaterThan(0);
  });

  it('says when only the draft finds the cards', async () => {
    await tryDraft(result([card('one', { stored: null })]));
    expect(await status()).toBe('PassEvery field is there on all 1 card.The stored selectors find no cards.');
    expect(line('Concert one')).toHaveTextContent('New');
    expect(slot().getByText('Card not found')).toBeInTheDocument();
  });

  it('tells a gap on a new card from one the stored selectors fill', async () => {
    const draft = { ...page('two'), date: null };
    const newCard = card('two', { stored: null, draft, missing: ['date'], newly_missing: ['date'] });
    await tryDraft(result([card('one'), newCard], { verdict: 'warning' }));
    expect(await status()).toBe('Warning1 card that only your draft finds misses a field.');
  });

  it('says when the draft finds no cards', async () => {
    await tryDraft(result([card('one', { draft: null })], { verdict: 'fail' }));
    expect(await status()).toBe('FailsYour draft finds no cards. The stored selectors find 1.');
  });

  it('mentions gaps the stored selectors have too', async () => {
    const gap = { ...page('one'), date: null };
    await tryDraft(result([card('one', { stored: gap, draft: gap, missing: ['date'] }), card('two')]));
    expect(await status()).toBe('Pass1 card misses a field, as with the stored selectors.');
    expect(line('Concert one')).toHaveTextContent('Same');
  });

  it('says when the event page didn’t load', async () => {
    await tryDraft(result([card('one')], { verdict: 'warning', detail_error: 'The event page didn’t load (HTTP 503).' }));
    expect(await status()).toBe('WarningThe event page didn’t load (HTTP 503). The description wasn’t tried.');
  });

  it('links a page only over http', async () => {
    const draft = { ...page('one'), link: 'javascript:alert(1)' };
    await tryDraft(result([card('one', { draft, changed: ['link'] })]));
    await status();
    const link = row(/^Link .*javascript/);
    expect(within(link).getByRole('link')).toHaveAttribute('href', 'https://kumu.ekm.ee/en/one/');
    expect(within(link).getByText('javascript:alert(1)')).toBeInTheDocument();
  });

  it('passes on why the site couldn’t be read', async () => {
    const user = await openRuntimeRow('Edit Kumu');
    mockPost.mockRejectedValue(new ApiError(502, 'Kumu’s listing page didn’t load (HTTP 403).'));
    await user.click(slot().getByRole('button', { name: 'Try draft' }));
    expect(await slot().findByRole('alert')).toHaveTextContent(
      'Kumu’s listing page didn’t load (HTTP 403). Try again later, or save without it.',
    );
  });

  describe('for a source with no listing page', () => {
    const event = (stored: string | null, draft: string | null, rest = {}) =>
      result([card('one', { stored: { description: stored }, draft: { description: draft }, ...rest })]);

    it('tries one event page and compares its description', async () => {
      await tryDraft(event('About it.', 'About it.'), 'Fienta');
      expect(await status()).toBe('PassYour draft finds the description.');
      expect(slot().getByText(/on the page of a recent Fienta event/)).toBeInTheDocument();
      expect(slot().queryByRole('row', { name: /^Cards / })).not.toBeInTheDocument();
      expect(cells(row(/^Description /))).toEqual(['About it.', 'About it.']);
    });

    it.each([
      ['About it.', 'Your draft finds no description on this page.'],
      [null, 'Neither finds a description on this page.'],
    ])('says when the draft finds none and the stored selector finds %s', async (stored, text) => {
      await tryDraft(event(stored, null, { missing: ['description'], newly_missing: stored ? ['description'] : [] }), 'Fienta');
      expect(await status()).toContain(text);
    });

    it('says when there is no event to try it on', async () => {
      await tryDraft(result([], { verdict: null }), 'Fienta');
      expect(await status()).toBe('Nothing to try it on yet. Fienta has no upcoming event in Event Radar.');
    });
  });
});
