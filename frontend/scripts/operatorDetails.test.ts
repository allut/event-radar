import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { operatorDetailsDefine } from './operatorDetails';

const ORIGINS = { dev: 'http://dev.test', build: 'https://build.test' };
const RELEASE = { CF_PAGES: '1', CF_PAGES_BRANCH: 'release' };
const BUILD = { command: 'build' } as const;

const fetchMock = vi.fn<typeof fetch>();
const warn = vi.spyOn(console, 'warn');

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock);
  fetchMock.mockReset();
  warn.mockReset();
});
afterEach(() => vi.unstubAllGlobals());

const answer = (body: unknown, status = 200) =>
  fetchMock.mockResolvedValue(new Response(JSON.stringify(body), { status }));

const baked = async (...args: Parameters<typeof operatorDetailsDefine>) =>
  JSON.parse((await operatorDetailsDefine(...args)).__OPERATOR_DETAILS__);

describe('a release build', () => {
  it('bakes the supplied details and null for the rest', async () => {
    answer({ name: 'Näide OÜ', registry_code: null, seat: 'Näite 1, Tallinn', vat_number: null });
    expect(await baked(BUILD, ORIGINS, RELEASE)).toEqual({
      name: 'Näide OÜ',
      registryCode: null,
      seat: 'Näite 1, Tallinn',
      vatNumber: null,
    });
    expect(fetchMock.mock.calls[0][0]).toBe('https://build.test/public/operator-details');
    expect(warn).not.toHaveBeenCalled();
  });

  it.each([
    ['the backend is unreachable', () => fetchMock.mockRejectedValue(new TypeError('fetch failed'))],
    ['the backend answers an error', () => answer({ detail: 'Not Found' }, 404)],
    ['the answer lacks a field', () => answer({ name: 'Näide OÜ', registry_code: null, seat: null })],
  ])('fails when %s', async (_case, arrange) => {
    arrange();
    await expect(operatorDetailsDefine(BUILD, ORIGINS, RELEASE)).rejects.toThrow(
      'https://build.test/public/operator-details',
    );
  });
});

describe('any other build and the dev server', () => {
  const NONE = { name: null, registryCode: null, seat: null, vatNumber: null };

  it.each([
    ['a preview build', BUILD, { CF_PAGES: '1', CF_PAGES_BRANCH: 'master' }, 'https://build.test'],
    ['a local build', BUILD, {}, 'https://build.test'],
    ['a local build of a branch called release', BUILD, { CF_PAGES_BRANCH: 'release' }, 'https://build.test'],
    ['the dev server', { command: 'serve' } as const, {}, 'http://dev.test'],
  ])('%s warns and bakes none when the fetch fails', async (_case, config, env, origin) => {
    fetchMock.mockRejectedValue(new TypeError('fetch failed'));
    expect(await baked(config, ORIGINS, env)).toEqual(NONE);
    expect(warn).toHaveBeenCalledWith(expect.stringContaining(`${origin}/public/operator-details`));
  });

  it('bakes the local backend\'s details into the dev server', async () => {
    answer({ name: 'Näide OÜ', registry_code: '12345678', seat: 'Näite 1, Tallinn', vat_number: 'EE123456789' });
    expect((await baked({ command: 'serve' }, ORIGINS, {})).name).toBe('Näide OÜ');
    expect(fetchMock.mock.calls[0][0]).toBe('http://dev.test/public/operator-details');
  });

  it('asks nothing for vite preview, which serves an already built bundle', async () => {
    expect(await operatorDetailsDefine({ command: 'serve', isPreview: true }, ORIGINS, RELEASE)).toEqual({});
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
