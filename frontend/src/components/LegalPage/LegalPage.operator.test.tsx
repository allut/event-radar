import { describe, expect, it, vi } from 'vitest';
import { waitFor } from '@testing-library/react';
import LegalPage from './LegalPage';
import { renderWithProviders } from '../../test/utils';
import { CONTACT_EMAIL } from '../../constants/core';
import type { LegalDocId } from '../../content/legal/loaders';

// The legal pages of a build with the Operator details baked in.
// LegalPage.slots.test.tsx covers a build with none.
const state = vi.hoisted(() => ({ locale: 'en' }));

vi.mock('../../lib/operatorDetails', () => ({
  OPERATOR_DETAILS: { name: 'Näide OÜ', registryCode: '12345678', seat: 'Näite 1, Tallinn', vatNumber: 'EE123456789' },
}));
vi.mock('../../lib/auth', () => ({
  getLocale: vi.fn(() => state.locale),
  getStoredLocale: vi.fn(() => state.locale),
  setLocale: vi.fn(),
  clearSignedInHint: vi.fn(),
  beginLogout: vi.fn(),
  isAuthenticated: vi.fn(() => false),
  subscribeAuth: vi.fn(() => () => {}),
}));
vi.mock('../TopBar', () => ({ default: () => null }));

async function renderDoc(docId: LegalDocId, locale: string) {
  state.locale = locale;
  const { container } = renderWithProviders(<LegalPage docId={docId} titleKey="ranking_link" />, {
    route: locale === 'et' ? '/' : `/${locale}`,
  });
  await waitFor(() => expect(container.querySelector('h1')).not.toBeNull());
  return container;
}

const paragraphs = (container: HTMLElement) => [...container.querySelectorAll('p')].map((p) => p.textContent);

describe('the Privacy notice', () => {
  it.each([
    ['en', `The data controller is Näide OÜ, Näite 1, Tallinn. For any privacy question or to exercise your rights, contact ${CONTACT_EMAIL}.`],
    ['et', `Vastutav töötleja on Näide OÜ, Näite 1, Tallinn. Privaatsusküsimuste või oma õiguste kasutamiseks võta ühendust ${CONTACT_EMAIL}.`],
    ['ru', `Контролёр данных — Näide OÜ, Näite 1, Tallinn. По любым вопросам конфиденциальности или для реализации ваших прав свяжитесь по адресу ${CONTACT_EMAIL}.`],
  ])('names the data controller, its seat and the contact address (%s)', async (locale, sentence) => {
    const container = await renderDoc('privacy', locale);
    expect(paragraphs(container)).toContain(sentence);
    expect(container.querySelector('mark')).toBeNull();
  });
});

describe('the Organizer terms', () => {
  it.each([
    ['en', 'Event Radar is operated by Näide OÜ, registry code 12345678, seat Näite 1, Tallinn, VAT number EE123456789 ('],
    ['et', 'Event Radarit haldab Näide OÜ, registrikood 12345678, asukoht Näite 1, Tallinn, käibemaksukohustuslase number EE123456789 ('],
    ['ru', 'Event Radar управляется Näide OÜ, регистрационный код 12345678, местонахождение Näite 1, Tallinn, номер плательщика НДС EE123456789 ('],
  ])('show every detail, with the name as supplied (%s)', async (locale, opening) => {
    const container = await renderDoc('organizerTerms', locale);
    expect(paragraphs(container).some((text) => text?.startsWith(opening))).toBe(true);
  });
});
