/// <reference types="node" />
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { takeHeavyRunLock } from './heavyRunLock';

describe('takeHeavyRunLock', () => {
  let dir: string;

  beforeEach(() => {
    dir = mkdtempSync(join(tmpdir(), 'heavy-run-lock-'));
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    rmSync(dir, { recursive: true });
    vi.restoreAllMocks();
  });

  it('makes a second run wait until the first releases the lock', async () => {
    const file = join(dir, 'lock');
    const order: string[] = [];
    const releaseFirst = await takeHeavyRunLock(file);
    const second = takeHeavyRunLock(file).then((release) => {
      order.push('second runs');
      return release;
    });

    await new Promise((resolve) => setTimeout(resolve, 300));
    order.push('first ends');
    await releaseFirst();
    await (await second)();

    expect(order).toEqual(['first ends', 'second runs']);
  });
});
