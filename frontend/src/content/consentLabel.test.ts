import { describe, expect, it } from 'vitest';
import { LOCALES } from '../_generated/sharedConstants';
import { t } from '../i18n';
import { FAQ_LOADERS } from './faq/loaders';
import { LEGAL_LOADERS } from './legal/loaders';

// A quoted name nested in a quote changes its marks, so compare without any.
const withoutQuotes = (text: string) => text.replace(/[«»„“”"]/g, '');

// Both pages tell the reader which Settings switch to look for, by its label.
describe.each(LOCALES.map((l) => l.code))('the email ad switch (%s)', (locale) => {
  it.each([
    ['FAQ', FAQ_LOADERS],
    ['ranking', LEGAL_LOADERS.ranking],
  ])('is named on the %s page as in Settings', async (_page, loaders) => {
    const doc = (await loaders[locale]()).default;
    expect(withoutQuotes(JSON.stringify(doc))).toContain(withoutQuotes(t('consent_label', locale)));
  });
});
