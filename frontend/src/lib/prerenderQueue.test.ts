import { describe, it, expect } from 'vitest';
import {
  PRERENDER_RETRY_MAX_ROUTES,
  PRERENDER_RETRY_WAIT_MS,
  RENDER_POOL_CONCURRENCY,
} from '../constants/prerender';
import {
  prioritizeRenderQueue,
  createBudgetedCursor,
  renderWithRetry,
  type QueueCandidate,
} from './prerenderQueue';

describe('prioritizeRenderQueue', () => {
  it('puts every home route ahead of every event route', () => {
    const items: QueueCandidate[] = [
      { eventId: 1, updatedAt: '2026-01-01T00:00:00.000Z' },
      { /* home, en */ },
      { eventId: 2, updatedAt: '2026-01-02T00:00:00.000Z' },
      { /* home, et */ },
    ];
    const result = prioritizeRenderQueue(items);
    expect(result.slice(0, 2)).toEqual([items[1], items[3]]);
    expect(result.slice(2)).toEqual([items[0], items[2]]);
  });

  it('orders event routes oldest-unrendered-first', () => {
    const newer = { eventId: 2, updatedAt: '2026-03-01T00:00:00.000Z' };
    const older = { eventId: 1, updatedAt: '2026-01-01T00:00:00.000Z' };
    const middle = { eventId: 3, updatedAt: '2026-02-01T00:00:00.000Z' };
    const result = prioritizeRenderQueue([newer, older, middle]);
    expect(result).toEqual([older, middle, newer]);
  });

  it('keeps stable relative order for ties (same updatedAt, or home vs. home)', () => {
    const homeEn: QueueCandidate & { locale: string } = { locale: 'en' };
    const homeEt: QueueCandidate & { locale: string } = { locale: 'et' };
    const evA: QueueCandidate & { locale: string } = { eventId: 1, updatedAt: '2026-01-01T00:00:00.000Z', locale: 'en' };
    const evB: QueueCandidate & { locale: string } = { eventId: 2, updatedAt: '2026-01-01T00:00:00.000Z', locale: 'et' };
    const result = prioritizeRenderQueue([evA, homeEn, evB, homeEt]);
    expect(result).toEqual([homeEn, homeEt, evA, evB]);
  });

  it('does not mutate the input array', () => {
    const items: QueueCandidate[] = [
      { eventId: 1, updatedAt: '2026-02-01T00:00:00.000Z' },
      {},
    ];
    const copy = [...items];
    prioritizeRenderQueue(items);
    expect(items).toEqual(copy);
  });
});

describe('createBudgetedCursor', () => {
  it('yields every index in order when the deadline never hits', () => {
    const cursor = createBudgetedCursor(3, Date.now() + 60_000);
    expect(cursor.next()).toBe(0);
    expect(cursor.next()).toBe(1);
    expect(cursor.next()).toBe(2);
    expect(cursor.next()).toBeNull();
    expect(cursor.remaining()).toEqual([]);
  });

  it('stops handing out indices once now() reaches the deadline, leaving the rest queued', () => {
    let now = 0;
    const clock = () => now;
    const cursor = createBudgetedCursor(5, 100, clock);
    expect(cursor.next()).toBe(0);
    expect(cursor.next()).toBe(1);
    now = 100;
    expect(cursor.next()).toBeNull();
    expect(cursor.remaining()).toEqual([2, 3, 4]);
  });

  it('returns null immediately for a budget that is already exhausted (artificially small budget)', () => {
    const cursor = createBudgetedCursor(4, 0, () => 1);
    expect(cursor.next()).toBeNull();
    expect(cursor.remaining()).toEqual([0, 1, 2, 3]);
  });

  it('handles a total of zero', () => {
    const cursor = createBudgetedCursor(0, Date.now() + 60_000);
    expect(cursor.next()).toBeNull();
    expect(cursor.remaining()).toEqual([]);
  });
});

describe('renderWithRetry', () => {
  /** A clock that only `sleep` (and a test, through `advance`) moves. */
  function fakeTime() {
    let ms = 0;
    const sleeps: number[] = [];
    return {
      sleeps,
      now: () => ms,
      advance: (by: number) => {
        ms += by;
      },
      sleep: async (by: number) => {
        sleeps.push(by);
        ms += by;
      },
    };
  }

  /** Fails each route as many times as `failuresByRoute` says, naming the attempt. */
  function flakyRender(failuresByRoute: Record<string, number>) {
    const attempts: string[] = [];
    const render = async (route: string): Promise<string | null> => {
      attempts.push(route);
      const attempt = attempts.filter((r) => r === route).length;
      return attempt <= (failuresByRoute[route] ?? 0) ? `${route} error ${attempt}` : null;
    };
    return { attempts, render };
  }

  const AMPLE_DEADLINE_MS = PRERENDER_RETRY_WAIT_MS * 10;

  it('renders a route that failed once again after the wait', async () => {
    const time = fakeTime();
    const { attempts, render } = flakyRender({ b: 1 });
    const outcome = await renderWithRetry(['a', 'b', 'c'], render, AMPLE_DEADLINE_MS, time.now, time.sleep);
    expect(attempts).toEqual(['a', 'b', 'c', 'b']);
    expect(time.sleeps).toEqual([PRERENDER_RETRY_WAIT_MS]);
    expect(outcome).toEqual({
      failed: [],
      retried: [{ item: 'b', failure: 'b error 1' }],
      unreached: [],
    });
  });

  it('reports a route that fails twice with its second failure', async () => {
    const time = fakeTime();
    const { attempts, render } = flakyRender({ b: 2 });
    const outcome = await renderWithRetry(['a', 'b'], render, AMPLE_DEADLINE_MS, time.now, time.sleep);
    expect(attempts).toEqual(['a', 'b', 'b']);
    expect(outcome.failed).toEqual([{ item: 'b', failure: 'b error 2' }]);
    expect(outcome.retried).toEqual([{ item: 'b', failure: 'b error 1' }]);
  });

  it('does not wait when every route renders', async () => {
    const time = fakeTime();
    const { render } = flakyRender({});
    const outcome = await renderWithRetry(['a', 'b'], render, AMPLE_DEADLINE_MS, time.now, time.sleep);
    expect(time.sleeps).toEqual([]);
    expect(outcome).toEqual({ failed: [], retried: [], unreached: [] });
  });

  it.each([
    { failures: PRERENDER_RETRY_MAX_ROUTES, retries: true },
    { failures: PRERENDER_RETRY_MAX_ROUTES + 1, retries: false },
  ])('with $failures failed routes, a second attempt happens: $retries', async ({ failures, retries }) => {
    const time = fakeTime();
    const routes = Array.from({ length: failures }, (_, i) => `route-${i}`);
    const { attempts, render } = flakyRender(Object.fromEntries(routes.map((route) => [route, 1])));
    const outcome = await renderWithRetry(routes, render, AMPLE_DEADLINE_MS, time.now, time.sleep);
    expect(time.sleeps).toHaveLength(retries ? 1 : 0);
    expect(attempts).toHaveLength(retries ? failures * 2 : failures);
    expect(outcome.failed).toHaveLength(retries ? 0 : failures);
    expect(outcome.retried).toHaveLength(retries ? failures : 0);
  });

  it.each([
    { deadline: PRERENDER_RETRY_WAIT_MS + 1, retries: true },
    { deadline: PRERENDER_RETRY_WAIT_MS, retries: false },
  ])('with a deadline of $deadline ms, a second attempt happens: $retries', async ({ deadline, retries }) => {
    const time = fakeTime();
    const { render } = flakyRender({ a: 1 });
    const outcome = await renderWithRetry(['a'], render, deadline, time.now, time.sleep);
    expect(time.sleeps).toHaveLength(retries ? 1 : 0);
    expect(outcome.failed).toEqual(retries ? [] : [{ item: 'a', failure: 'a error 1' }]);
  });

  it('keeps the first failure of a route the deadline cuts off before its second attempt', async () => {
    const time = fakeTime();
    // One more route than there are lanes, so the last one waits for a free lane.
    const routes = Array.from({ length: RENDER_POOL_CONCURRENCY + 1 }, (_, i) => `route-${i}`);
    const { attempts, render } = flakyRender(Object.fromEntries(routes.map((route) => [route, 1])));
    const slowSecondAttempt = async (route: string) => {
      const failure = await render(route);
      if (time.sleeps.length > 0) time.advance(AMPLE_DEADLINE_MS);
      return failure;
    };
    const outcome = await renderWithRetry(routes, slowSecondAttempt, AMPLE_DEADLINE_MS, time.now, time.sleep);
    const cutOff = routes.filter((route) => attempts.filter((r) => r === route).length === 1);
    expect(cutOff).not.toEqual([]);
    expect(outcome.failed).toEqual(cutOff.map((item) => ({ item, failure: `${item} error 1` })));
    expect(outcome.unreached).toEqual([]);
  });

  it('reports routes the deadline left without an attempt', async () => {
    const time = fakeTime();
    const { render } = flakyRender({});
    const routes = Array.from({ length: RENDER_POOL_CONCURRENCY + 2 }, (_, i) => `route-${i}`);
    const slowRender = async (route: string) => {
      const failure = await render(route);
      time.advance(AMPLE_DEADLINE_MS);
      return failure;
    };
    const outcome = await renderWithRetry(routes, slowRender, AMPLE_DEADLINE_MS, time.now, time.sleep);
    expect(outcome.unreached.length).toBeGreaterThan(0);
    expect(outcome.unreached).toEqual(routes.slice(-outcome.unreached.length));
    expect(outcome.failed).toEqual([]);
    expect(time.sleeps).toEqual([]);
  });
});
