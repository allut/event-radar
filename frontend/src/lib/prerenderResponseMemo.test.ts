import { describe, it, expect, vi } from 'vitest';
import { createResponseMemo, type MemoizedResponse } from './prerenderResponseMemo';

function response(status: number, body = '{}'): MemoizedResponse {
  return { status, contentType: 'application/json', body: Buffer.from(body) };
}

describe('createResponseMemo', () => {
  it('shares one load between concurrent requests for the same key', async () => {
    const load = vi.fn(async () => response(200, '{"today_count":4}'));
    const memo = createResponseMemo(load);

    const [a, b, c] = await Promise.all([memo.get('?locale=et'), memo.get('?locale=et'), memo.get('?locale=et')]);

    expect(load).toHaveBeenCalledTimes(1);
    expect(a.body.toString()).toBe('{"today_count":4}');
    expect(b).toBe(a);
    expect(c).toBe(a);
  });

  it('reloads after a non-OK answer instead of serving it to every later page', async () => {
    const load = vi
      .fn<(key: string) => Promise<MemoizedResponse>>()
      .mockResolvedValueOnce(response(429))
      .mockResolvedValueOnce(response(200, '{"today_count":4}'));
    const memo = createResponseMemo(load);

    expect((await memo.get('?locale=et')).status).toBe(429);
    expect((await memo.get('?locale=et')).status).toBe(200);
    expect((await memo.get('?locale=et')).status).toBe(200);
    expect(load).toHaveBeenCalledTimes(2);
  });

  it('reloads after a failed load', async () => {
    const load = vi
      .fn<(key: string) => Promise<MemoizedResponse>>()
      .mockRejectedValueOnce(new TypeError('fetch failed'))
      .mockResolvedValueOnce(response(200));
    const memo = createResponseMemo(load);

    await expect(memo.get('?locale=et')).rejects.toThrow('fetch failed');
    expect((await memo.get('?locale=et')).status).toBe(200);
    expect(load).toHaveBeenCalledTimes(2);
  });

  it('keeps each key separate', async () => {
    const load = vi.fn(async (key: string) => response(200, key));
    const memo = createResponseMemo(load);

    expect((await memo.get('?locale=et')).body.toString()).toBe('?locale=et');
    expect((await memo.get('?locale=ru')).body.toString()).toBe('?locale=ru');
    expect(load).toHaveBeenCalledTimes(2);
  });
});
