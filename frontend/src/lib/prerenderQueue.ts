/** Priority-queue, time-box and retry primitives for the incremental prerender
 * render pass (issues #82, #745). No I/O and no Playwright: the caller passes in
 * the rendering, and a clock and sleep are injectable, so the ordering, cap and
 * retry behavior is unit-testable without a real browser or a real wait. Wired
 * into scripts/prerender.ts's render loop. Mirrors src/lib/prerenderChain.ts's
 * decomposition (issue #81): the stateful script owns I/O, this module owns the
 * decision logic. */

import {
  PRERENDER_RETRY_MAX_ROUTES,
  PRERENDER_RETRY_WAIT_MS,
  RENDER_POOL_CONCURRENCY,
} from '../constants/prerender';

export interface QueueCandidate {
  /** Set for /events/:id targets only — mirrors PrerenderTarget.eventId in
   * scripts/prerender.ts. Home routes carry neither this nor updatedAt. */
  eventId?: number;
  /** ISO Event.updated_at — set alongside eventId only. */
  updatedAt?: string;
}

/** Orders `items` home-routes-first (all locales), then event routes
 * oldest-unrendered-first by `updatedAt`. A stable sort, so items that tie
 * (home routes against each other, or same-`updatedAt` event routes across
 * locale variants) keep their relative input order. */
export function prioritizeRenderQueue<T extends QueueCandidate>(items: T[]): T[] {
  return [...items]
    // Date.parse once per item, not twice per comparison.
    .map((item, index) => ({
      item,
      index,
      ts: item.eventId === undefined ? 0 : Date.parse(item.updatedAt as string),
    }))
    .sort((a, b) => {
      const aIsHome = a.item.eventId === undefined;
      const bIsHome = b.item.eventId === undefined;
      if (aIsHome !== bIsHome) return aIsHome ? -1 : 1;
      if (!aIsHome && !bIsHome) {
        const diff = a.ts - b.ts;
        if (diff !== 0) return diff;
      }
      return a.index - b.index;
    })
    .map(({ item }) => item);
}

export interface BudgetedCursor {
  /** Returns the next not-yet-claimed index, or `null` once the queue is
   * exhausted or `now()` has reached `deadlineMs` — the hard-cap stopping
   * point. Never blocks/waits; callers stop pulling once they see `null`. */
  next(): number | null;
  /** Indices never claimed because the deadline hit first — the routes that
   * stay queued for the next round/cadence tick (issue #82's "queue
   * remaining" count). Empty once the cap wasn't hit before the queue drained. */
  remaining(): number[];
}

/** A single-cursor, budget-aware index allocator shared by every concurrent
 * render-pool lane below and by mapPool in scripts/prerender.ts — plain incrementing state, safe
 * under concurrent async workers since JS only interleaves at `await`
 * points and `next()` itself awaits nothing. `now` is injectable so the cap
 * is verifiable with a fake clock instead of a real 10-minute wait. */
export function createBudgetedCursor(
  total: number,
  deadlineMs: number,
  now: () => number = Date.now,
): BudgetedCursor {
  let cursor = 0;
  return {
    next(): number | null {
      if (cursor >= total || now() >= deadlineMs) return null;
      return cursor++;
    },
    remaining(): number[] {
      return Array.from({ length: Math.max(0, total - cursor) }, (_, i) => cursor + i);
    },
  };
}

export interface FailedRender<T, F> {
  item: T;
  failure: F;
}

export interface RenderOutcome<T, F> {
  /** Routes that never rendered, each with its latest failure. */
  failed: FailedRender<T, F>[];
  /** Routes queued for a second attempt, each with its first failure. The
   * deadline can still cut one off, which leaves it in `failed` too. */
  retried: FailedRender<T, F>[];
  /** Routes the deadline left without any attempt. */
  unreached: T[];
}

type Render<T, F> = (item: T) => Promise<F | null>;

/** One pass over `queue` through RENDER_POOL_CONCURRENCY lanes. */
async function renderPass<T, F>(
  queue: T[],
  render: Render<T, F>,
  deadlineMs: number,
  now: () => number,
): Promise<{ failed: FailedRender<T, F>[]; unreached: T[] }> {
  const failed: FailedRender<T, F>[] = [];
  const cursor = createBudgetedCursor(queue.length, deadlineMs, now);
  async function lane(): Promise<void> {
    for (;;) {
      const i = cursor.next();
      if (i === null) break;
      const failure = await render(queue[i]);
      if (failure !== null) failed.push({ item: queue[i], failure });
    }
  }
  await Promise.all(Array.from({ length: Math.min(RENDER_POOL_CONCURRENCY, queue.length) }, lane));
  return { failed, unreached: cursor.remaining().map((i) => queue[i]) };
}

/** Renders `queue`, then gives the routes that failed one more attempt after
 * PRERENDER_RETRY_WAIT_MS (issue #745). No second attempt when more than
 * PRERENDER_RETRY_MAX_ROUTES failed, or when the wait would reach the deadline.
 * `render` resolves to `null` on success and to the failure's details
 * otherwise; a rejection aborts the whole run. */
export async function renderWithRetry<T, F>(
  queue: T[],
  render: Render<T, F>,
  deadlineMs: number,
  now: () => number = Date.now,
  sleep: (ms: number) => Promise<void> = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
): Promise<RenderOutcome<T, F>> {
  const first = await renderPass(queue, render, deadlineMs, now);
  const waitFitsBudget = now() + PRERENDER_RETRY_WAIT_MS < deadlineMs;
  if (
    first.failed.length === 0 ||
    first.failed.length > PRERENDER_RETRY_MAX_ROUTES ||
    !waitFitsBudget
  ) {
    return { ...first, retried: [] };
  }
  await sleep(PRERENDER_RETRY_WAIT_MS);
  const second = await renderPass(first.failed.map(({ item }) => item), render, deadlineMs, now);
  // A route the deadline cut off before its second attempt still failed once.
  const cutOff = first.failed.filter(({ item }) => second.unreached.includes(item));
  return {
    failed: [...second.failed, ...cutOff],
    retried: first.failed,
    unreached: first.unreached,
  };
}
